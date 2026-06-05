from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path

import pytest

from gpuwatch.core.checkout_lock import CheckoutLock
from gpuwatch.core.checkout_orchestrator import (
    CheckoutConfig, CheckoutOrchestrator, OrchestratorOutcome,
)
from gpuwatch.core.condition_verifier import ConditionSignals
from gpuwatch.core.confirmation import ConfirmationGate
from gpuwatch.core.confirmation_coordinator import (
    ConfirmationCoordinator,
)
from gpuwatch.core.pre_click_verifier import (
    ExpectedPayment, ExpectedShipTo, ReviewPageData,
)
from gpuwatch.core.tokens import ConfirmedPurchaseToken
from gpuwatch.core.types import AttemptState
from gpuwatch.notify.router import Router
from gpuwatch.notify.telegram import (
    FakeTelegramTransport, TelegramNotifier, TelegramSettings,
)
from gpuwatch.state.db import open_db
from gpuwatch.state.models import Listing
from gpuwatch.state.repo import Repo
from gpuwatch.vendors.base import CheckoutResult, CheckResult, VendorAdapter

pytestmark = pytest.mark.integration


class _FakeAdapter(VendorAdapter):
    """Records what methods were called, returns canned results."""

    name = "fakevendor"

    def __init__(
        self,
        *,
        review_data: ReviewPageData,
        place_order_result: CheckoutResult | Exception,
        screenshot_bytes: bytes = b"\x89PNG\x0d\x0a\x1a\x0a",
    ) -> None:
        self.calls: list[str] = []
        self._review = review_data
        self._place_result = place_order_result
        self._png = screenshot_bytes

    async def check_stock(self) -> list[CheckResult]:
        return []

    async def add_to_cart(self, url: str) -> None:
        self.calls.append("add_to_cart")

    async def proceed_to_review(self) -> dict[str, object]:
        self.calls.append("proceed_to_review")
        return self._review.model_dump()

    async def place_order(self, token: ConfirmedPurchaseToken) -> CheckoutResult:
        self.calls.append("place_order")
        if isinstance(self._place_result, Exception):
            raise self._place_result
        return self._place_result

    async def watch_order(self, order_number: str) -> str:
        return "placed"

    # Test-only: pretend the adapter exposes a page for screenshot.
    def page(self):  # noqa: ANN201
        png = self._png

        class _P:
            async def screenshot(self, *, path: str, full_page: bool) -> bytes:
                Path(path).write_bytes(png)
                return png

        return _P()


class _NoopEmail:
    async def send(self, *, subject, body, attachment=None) -> None:
        return None


def _good_review() -> ReviewPageData:
    return ReviewPageData(
        total_cents=199_999, quantity=1,
        card_last4="4242", card_exp_month=12, card_exp_year=2030, card_brand="visa",
        ship_name="Sidar", ship_street_number="123", ship_zip="94107",
        signals=ConditionSignals(
            vendor="bestbuy", url="https://bestbuy.com/site/x.p",
            page_text="RTX 5090 FE", breadcrumb_text="Graphics",
            jsonld_condition="https://schema.org/NewCondition",
            sold_by="Best Buy", ships_from="Best Buy",
        ),
    )


async def _build(tmp_path: Path, *, dry_run: bool, place_result, review=None) -> tuple:
    engine = open_db(tmp_path / "c.db", passphrase=None)
    repo = Repo(engine)
    now = datetime.now(UTC)
    listing_id = repo.upsert_listing(Listing(
        vendor="bestbuy", vendor_sku="sku1", url="https://x", title="RTX 5090 FE",
        brand="FE", model=None, match_tier=1, first_seen=now, last_seen=now,
    ))
    tg = TelegramNotifier(TelegramSettings(bot_token="b", chat_id="c"), transport=FakeTelegramTransport())
    router = Router(primary=tg, fallback=_NoopEmail(), repo=repo)
    gate = ConfirmationGate(signing_key="orch-test-signing-key-32-chars!!!")
    coord = ConfirmationCoordinator(gate=gate, router=router)
    adapter = _FakeAdapter(
        review_data=review or _good_review(),
        place_order_result=place_result,
    )
    orch = CheckoutOrchestrator(
        repo=repo,
        coordinator=coord,
        checkout_lock=CheckoutLock(),
        config=CheckoutConfig(
            payment=ExpectedPayment(card_last4="4242", card_exp_month=12, card_exp_year=2030, card_brand="visa"),
            ship_to=ExpectedShipTo.of(name="Sidar", street_number="123", zip="94107"),
            screenshots_dir=tmp_path / "shots",
            full_auto_after_first=False,
            dry_run=dry_run,
        ),
        adapter=adapter,
    )
    return orch, adapter, coord, repo, listing_id


async def _auto_confirm(coord: ConfirmationCoordinator) -> None:
    await asyncio.sleep(0.02)
    for j in coord._pending_jtis():
        coord.submit_callback(jti=j, decision="confirm")


async def test_dry_run_stops_at_confirmed_then_abandons(tmp_path: Path) -> None:
    orch, adapter, coord, repo, lid = await _build(
        tmp_path, dry_run=True,
        place_result=CheckoutResult(success=True, order_number="ORD-1"),
    )
    task = asyncio.create_task(_auto_confirm(coord))
    result = await orch.run(listing_id=lid, expected_total_cents=199_999, product_url="https://x")
    await task
    assert result.outcome is OrchestratorOutcome.DRY_RUN
    # place_order must NOT have been called.
    assert "place_order" not in adapter.calls
    # Attempt ended ABANDONED with reason=dry-run.
    latest = repo.get_attempt(result.attempt_id)
    assert latest.state is AttemptState.ABANDONED
    assert latest.failure_reason == "dry-run"


async def test_live_confirm_places_order(tmp_path: Path) -> None:
    orch, adapter, coord, repo, lid = await _build(
        tmp_path, dry_run=False,
        place_result=CheckoutResult(success=True, order_number="ORD-42"),
    )
    task = asyncio.create_task(_auto_confirm(coord))
    result = await orch.run(listing_id=lid, expected_total_cents=199_999, product_url="https://x")
    await task
    assert result.outcome is OrchestratorOutcome.SUCCEEDED
    assert "place_order" in adapter.calls
    latest = repo.get_attempt(result.attempt_id)
    assert latest.state is AttemptState.SUCCEEDED
    assert latest.order_number == "ORD-42"


async def test_live_cancel_abandons(tmp_path: Path) -> None:
    orch, adapter, coord, repo, lid = await _build(
        tmp_path, dry_run=False,
        place_result=CheckoutResult(success=True, order_number="X"),
    )

    async def _cancel() -> None:
        await asyncio.sleep(0.02)
        for j in coord._pending_jtis():
            coord.submit_callback(jti=j, decision="cancel")

    task = asyncio.create_task(_cancel())
    result = await orch.run(listing_id=lid, expected_total_cents=199_999, product_url="https://x")
    await task
    assert result.outcome is OrchestratorOutcome.USER_CANCELLED
    assert "place_order" not in adapter.calls
    assert repo.get_attempt(result.attempt_id).state is AttemptState.ABANDONED


async def test_pre_click_fail_aborts_before_confirmation(tmp_path: Path) -> None:
    bad_review = _good_review().model_copy(update={"card_last4": "9999"})
    orch, adapter, coord, repo, lid = await _build(
        tmp_path, dry_run=False,
        place_result=CheckoutResult(success=True, order_number="X"),
        review=bad_review,
    )
    result = await orch.run(listing_id=lid, expected_total_cents=199_999, product_url="https://x")
    assert result.outcome is OrchestratorOutcome.PRE_CLICK_REJECTED
    # No confirmation prompt was even sent.
    assert coord._pending_jtis() == []
    assert "place_order" not in adapter.calls
    a = repo.get_attempt(result.attempt_id)
    assert a.state is AttemptState.ABANDONED
    assert "card_last4" in (a.failure_reason or "")


async def test_place_order_exception_marks_unknown(tmp_path: Path) -> None:
    orch, adapter, coord, repo, lid = await _build(
        tmp_path, dry_run=False,
        place_result=RuntimeError("timed out after click"),
    )
    task = asyncio.create_task(_auto_confirm(coord))
    result = await orch.run(listing_id=lid, expected_total_cents=199_999, product_url="https://x")
    await task
    assert result.outcome is OrchestratorOutcome.UNKNOWN_POST_CLICK
    assert repo.get_attempt(result.attempt_id).state is AttemptState.UNKNOWN


async def test_lock_contention_surfaces(tmp_path: Path) -> None:
    """Two concurrent orchestrators compete for the global lock; second
    surfaces LOCK_BUSY rather than both running."""
    engine = open_db(tmp_path / "lc.db", passphrase=None)
    repo = Repo(engine)
    now = datetime.now(UTC)
    lid = repo.upsert_listing(Listing(
        vendor="bestbuy", vendor_sku="s", url="u", title="t", brand="FE",
        model=None, match_tier=1, first_seen=now, last_seen=now,
    ))
    tg = TelegramNotifier(TelegramSettings(bot_token="b", chat_id="c"), transport=FakeTelegramTransport())
    router = Router(primary=tg, fallback=_NoopEmail(), repo=repo)
    gate = ConfirmationGate(signing_key="orch-lock-test-key-32-characters!")
    coord = ConfirmationCoordinator(gate=gate, router=router)
    shared_lock = CheckoutLock()

    def _build_orch():
        adapter = _FakeAdapter(
            review_data=_good_review(),
            place_order_result=CheckoutResult(success=True, order_number="X"),
        )
        return CheckoutOrchestrator(
            repo=repo, coordinator=coord, checkout_lock=shared_lock,
            config=CheckoutConfig(
                payment=ExpectedPayment(card_last4="4242", card_exp_month=12,
                                        card_exp_year=2030, card_brand="visa"),
                ship_to=ExpectedShipTo.of(name="Sidar", street_number="123", zip="94107"),
                screenshots_dir=tmp_path / "shots",
                full_auto_after_first=False, dry_run=True,
                lock_timeout_seconds=0.05,
            ),
        ), adapter

    orch1, _ = _build_orch()
    orch2, _ = _build_orch()

    # Override one orch's adapter with a slow one to hold the lock.
    class _SlowAdapter(_FakeAdapter):
        async def proceed_to_review(self) -> dict[str, object]:
            await asyncio.sleep(0.2)
            return await super().proceed_to_review()

    slow = _SlowAdapter(
        review_data=_good_review(),
        place_order_result=CheckoutResult(success=True, order_number="X"),
    )
    orch1._adapter_factory = lambda _url: slow  # type: ignore[attr-defined]
    fast = _FakeAdapter(review_data=_good_review(),
                        place_order_result=CheckoutResult(success=True, order_number="X"))
    orch2._adapter_factory = lambda _url: fast  # type: ignore[attr-defined]

    t1 = asyncio.create_task(
        orch1.run(listing_id=lid, expected_total_cents=199_999, product_url="https://1")
    )
    await asyncio.sleep(0.02)
    t2 = asyncio.create_task(
        orch2.run(listing_id=lid, expected_total_cents=199_999, product_url="https://2")
    )
    r1, r2 = await asyncio.gather(t1, t2)
    outcomes = {r1.outcome, r2.outcome}
    assert OrchestratorOutcome.LOCK_BUSY in outcomes
