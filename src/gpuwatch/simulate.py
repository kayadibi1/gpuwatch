"""Simulate an in-stock event through the full detection + confirmation
pipeline WITHOUT touching real vendor sites or cart/checkout code.

Used by:
  - `gpuwatch simulate-instock <vendor>` CLI
  - `tests/integration/test_simulate_instock.py`
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import structlog

from gpuwatch.core.condition_verifier import ConditionSignals, ConditionVerifier
from gpuwatch.core.confirmation_coordinator import (
    ConfirmationCoordinator, ConfirmationOutcome,
)
from gpuwatch.core.types import AttemptState
from gpuwatch.notify.router import NotificationRequest, Router
from gpuwatch.state.models import Listing, Observation, PurchaseAttempt
from gpuwatch.state.repo import Repo
from gpuwatch.vendors._http_adapter import parse_product_page
from gpuwatch.vendors._selectors import load_selectors
from gpuwatch.vendors.matcher import classify

log = structlog.get_logger(__name__)

# Where each vendor's selectors.yaml lives.
_VENDOR_PKG = Path(__file__).resolve().parent / "vendors"
_VENDOR_SELECTORS = {
    "bestbuy": _VENDOR_PKG / "bestbuy" / "selectors.yaml",
    "newegg": _VENDOR_PKG / "newegg" / "selectors.yaml",
    "bhphoto": _VENDOR_PKG / "bhphoto" / "selectors.yaml",
}


@dataclass
class SimulateResult:
    outcome: ConfirmationOutcome | None
    stopped_before_cart_add: bool = True
    rejected_reason: str | None = None
    listing_id: int | None = None
    attempt_id: int | None = None


async def simulate_instock_pipeline(
    *,
    vendor: str,
    repo: Repo,
    router: Router,
    coordinator: ConfirmationCoordinator,
    fixture_html: Path,
    ttl_seconds: int = 120,
) -> SimulateResult:
    if vendor not in _VENDOR_SELECTORS:
        return SimulateResult(outcome=None, rejected_reason=f"unknown vendor: {vendor}")

    selectors = load_selectors(_VENDOR_SELECTORS[vendor])
    html = fixture_html.read_text(encoding="utf-8")
    url = f"https://sim.example.com/{vendor}/{fixture_html.stem}"
    ships_from_default = {
        "bestbuy": "Best Buy", "newegg": "Newegg", "bhphoto": "B&H Photo Video",
    }[vendor]

    parsed = parse_product_page(
        html=html, url=url, vendor=vendor, selectors=selectors,
        ships_from_default=ships_from_default,
    )
    if parsed is None:
        return SimulateResult(outcome=None, rejected_reason="parse failed")

    sig = parsed.signals
    vres = ConditionVerifier().verify(sig)
    if not vres.passed:
        await router.send(NotificationRequest(
            kind="near_miss", dedup_key=f"sim:{vendor}:{fixture_html.name}:cond",
            text=f"[simulate] {vendor} rejected: {vres.reject_reason}",
        ))
        return SimulateResult(outcome=None, rejected_reason=vres.reject_reason)

    match = classify(title=parsed.title, price_cents=parsed.price_cents)
    if not match.matches:
        await router.send(NotificationRequest(
            kind="near_miss", dedup_key=f"sim:{vendor}:{fixture_html.name}:match",
            text=f"[simulate] {vendor} not a match: {match.reason}",
        ))
        return SimulateResult(outcome=None, rejected_reason=match.reason)

    now = datetime.now(UTC)
    listing_id = repo.upsert_listing(Listing(
        vendor=vendor, vendor_sku=fixture_html.stem, url=url, title=parsed.title,
        brand=match.brand, model=None, match_tier=int(match.tier),
        first_seen=now, last_seen=now,
    ))
    repo.record_observation(Observation(
        listing_id=listing_id, ts=now, price_cents=parsed.price_cents,
        in_stock=parsed.in_stock, condition=vres.condition,
        seller_raw=str(sig.sold_by or ""),
        signals_json="{}", parse_method="simulate",
    ))
    attempt_id = repo.insert_attempt(PurchaseAttempt(
        listing_id=listing_id, vendor=vendor, state=AttemptState.ATTEMPTING,
        started_at=now, last_state_at=now,
        expected_total=parsed.price_cents or 0, quantity=1,
    ))

    caption = (
        f"[simulate] {vendor} in-stock:\n{parsed.title}\n"
        f"Price: ${(parsed.price_cents or 0)/100:.2f}\n"
        f"Tier: {match.tier.name if match.tier else '?'}\n"
        "This is a simulation; no purchase will be placed."
    )
    outcome, _token = await coordinator.prompt_and_wait(
        attempt_id=attempt_id, caption=caption, ttl_seconds=ttl_seconds,
    )
    # Simulation stops here -- Phase 4 will wire place_order.
    return SimulateResult(
        outcome=outcome, stopped_before_cart_add=True,
        listing_id=listing_id, attempt_id=attempt_id,
    )
