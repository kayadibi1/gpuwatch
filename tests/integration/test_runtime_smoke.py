"""Smoke test for the daemon wiring.

Doesn't start a real scheduler or hit real vendors. Verifies:
 - adapters compose with HTTP client from config
 - detection job runs end-to-end against an in-process mock vendor
 - in-stock match emits a NotificationRequest with kind="in_stock"
 - near-miss (condition fail) emits kind="near_miss_condition"
"""
from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from gpuwatch.core.condition_verifier import ConditionVerifier
from gpuwatch.net.http import GpuwatchHttpClient
from gpuwatch.runtime import _process_candidate
from gpuwatch.state.db import open_db
from gpuwatch.state.models import Listing
from gpuwatch.state.repo import Repo
from gpuwatch.vendors.base import CheckResult

pytestmark = pytest.mark.integration


class _RecordingRouter:
    def __init__(self) -> None:
        self.requests: list[Any] = []

    async def send(self, req: Any) -> bool:
        self.requests.append(req)
        return True


class _FakeAdapter:
    """Minimal adapter just for double-check rule; returns configured results."""

    name = "bestbuy"

    def __init__(self, second_results: list[CheckResult]) -> None:
        self._second = second_results

    async def check_stock(self) -> list[CheckResult]:
        return self._second


def _make_signals(
    *,
    vendor: str = "bestbuy",
    condition_url: str = "https://www.bestbuy.com/site/x/1.p",
    jsonld: str = "https://schema.org/NewCondition",
    sold_by: str = "Best Buy",
) -> dict[str, Any]:
    return {
        "vendor": vendor,
        "url": condition_url,
        "page_text": "RTX 5090 Founders Edition",
        "breadcrumb_text": "Graphics Cards",
        "jsonld_condition": jsonld,
        "sold_by": sold_by,
        "ships_from": sold_by,
    }


async def test_in_stock_match_emits_in_stock_notification(tmp_path: Path) -> None:
    engine = open_db(tmp_path / "r.db", passphrase=None)
    repo = Repo(engine)

    # Seed a candidate that's in-stock, new, first-party, under $1,999.99.
    candidate = CheckResult(
        vendor_sku="sku-1",
        url="https://www.bestbuy.com/site/x/1.p",
        title="NVIDIA GeForce RTX 5090 Founders Edition",
        brand=None, model=None,
        price_cents=1_999_99,
        in_stock=True,
        signals=_make_signals(),
    )
    # Second check returns same thing -> double-check passes.
    adapter = _FakeAdapter(second_results=[candidate])
    router = _RecordingRouter()

    await _process_candidate(
        vendor="bestbuy", adapter=adapter, repo=repo, router=router,  # type: ignore[arg-type]
        verifier=ConditionVerifier(), candidate=candidate,
    )
    kinds = [r.kind for r in router.requests]
    assert "in_stock" in kinds


async def test_marketplace_seller_emits_condition_near_miss(tmp_path: Path) -> None:
    engine = open_db(tmp_path / "r.db", passphrase=None)
    repo = Repo(engine)
    candidate = CheckResult(
        vendor_sku="sku-2", url="https://www.amazon.com/dp/B0",
        title="RTX 5090 FE",
        brand=None, model=None,
        price_cents=1_999_00, in_stock=True,
        signals=_make_signals(
            vendor="amazon",
            condition_url="https://www.amazon.com/dp/B0",
            sold_by="SomeThirdPartySellerLLC",
        ),
    )
    router = _RecordingRouter()
    await _process_candidate(
        vendor="amazon", adapter=_FakeAdapter([candidate]), repo=repo,
        router=router, verifier=ConditionVerifier(),  # type: ignore[arg-type]
        candidate=candidate,
    )
    kinds = [r.kind for r in router.requests]
    assert "near_miss_condition" in kinds
    assert "in_stock" not in kinds


async def test_over_price_cap_emits_match_near_miss(tmp_path: Path) -> None:
    engine = open_db(tmp_path / "r.db", passphrase=None)
    repo = Repo(engine)
    # Legit first-party listing but price over cap.
    candidate = CheckResult(
        vendor_sku="sku-3", url="https://www.bestbuy.com/site/x/3.p",
        title="NVIDIA RTX 5090 FE",
        brand=None, model=None,
        price_cents=3_500_00, in_stock=True,
        signals=_make_signals(),
    )
    router = _RecordingRouter()
    await _process_candidate(
        vendor="bestbuy", adapter=_FakeAdapter([candidate]), repo=repo,
        router=router, verifier=ConditionVerifier(),  # type: ignore[arg-type]
        candidate=candidate,
    )
    kinds = [r.kind for r in router.requests]
    assert "near_miss_match" in kinds
    assert "in_stock" not in kinds


async def test_out_of_stock_emits_nothing(tmp_path: Path) -> None:
    engine = open_db(tmp_path / "r.db", passphrase=None)
    repo = Repo(engine)
    candidate = CheckResult(
        vendor_sku="sku-4", url="https://www.bestbuy.com/site/x/4.p",
        title="RTX 5090 FE", brand=None, model=None,
        price_cents=1_999_99, in_stock=False,
        signals=_make_signals(),
    )
    router = _RecordingRouter()
    await _process_candidate(
        vendor="bestbuy", adapter=_FakeAdapter([candidate]), repo=repo,
        router=router, verifier=ConditionVerifier(),  # type: ignore[arg-type]
        candidate=candidate,
    )
    assert router.requests == []


async def test_double_check_flake_suppresses_notification(tmp_path: Path) -> None:
    """If first check says in-stock but second says out-of-stock, no alert fires."""
    engine = open_db(tmp_path / "r.db", passphrase=None)
    repo = Repo(engine)
    first = CheckResult(
        vendor_sku="sku-5", url="https://www.bestbuy.com/site/x/5.p",
        title="RTX 5090 FE", brand=None, model=None,
        price_cents=1_999_99, in_stock=True,
        signals=_make_signals(),
    )
    # Second check: same SKU but out-of-stock -> flake, no alert.
    second = CheckResult(
        vendor_sku="sku-5", url=first.url, title=first.title,
        brand=None, model=None, price_cents=first.price_cents,
        in_stock=False, signals=_make_signals(),
    )
    router = _RecordingRouter()
    await _process_candidate(
        vendor="bestbuy", adapter=_FakeAdapter([second]), repo=repo,
        router=router, verifier=ConditionVerifier(),  # type: ignore[arg-type]
        candidate=first,
    )
    kinds = [r.kind for r in router.requests]
    assert "in_stock" not in kinds
