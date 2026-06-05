from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from gpuwatch.core.condition_verifier import ConditionSignals, ConditionVerifier
from gpuwatch.core.types import Condition
from gpuwatch.net.http import GpuwatchHttpClient
from gpuwatch.state.db import open_db
from gpuwatch.state.models import Listing, Observation
from gpuwatch.state.repo import Repo
from gpuwatch.vendors.bestbuy.adapter import BestBuyAdapter
from gpuwatch.vendors.matcher import classify
from tests.integration.mock_server import mock_vendor_server

pytestmark = pytest.mark.integration
FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


async def test_full_detection_pipeline_records_observation(tmp_path: Path) -> None:
    routes = {
        "/site/6543210.p": FIXTURES / "bestbuy" / "in_stock_5090_fe.html",
    }
    async with mock_vendor_server(routes) as base_url:
        http = GpuwatchHttpClient(timeout=5.0, max_retries=0)
        adapter = BestBuyAdapter(
            product_urls=[f"{base_url}/site/6543210.p"],
            http=http,
        )
        results = await adapter.check_stock()
        await http.aclose()

    assert len(results) == 1
    r = results[0]
    assert r.in_stock is True
    assert r.price_cents == 199_999

    # Run through the verifier and matcher.
    sig = ConditionSignals.model_validate(r.signals)
    vres = ConditionVerifier().verify(sig)
    assert vres.condition is Condition.NEW_FIRST_PARTY

    match = classify(title=r.title, price_cents=r.price_cents)
    assert match.matches
    assert match.brand == "FE"

    # Persist to DB.
    engine = open_db(tmp_path / "obs.db", passphrase=None)
    repo = Repo(engine)
    now = datetime.now(UTC)
    listing_id = repo.upsert_listing(
        Listing(
            vendor="bestbuy", vendor_sku=r.vendor_sku, url=r.url, title=r.title,
            brand=match.brand, model=None, match_tier=int(match.tier),
            first_seen=now, last_seen=now,
        )
    )
    repo.record_observation(
        Observation(
            listing_id=listing_id, ts=now, price_cents=r.price_cents,
            in_stock=r.in_stock, condition=vres.condition,
            seller_raw=str(r.signals.get("sold_by") or ""),
            signals_json="{}", parse_method="json-ld",
        )
    )
    obs = repo.recent_observations(listing_id, limit=5)
    assert len(obs) == 1


async def test_rejects_marketplace_seller_through_verifier(tmp_path: Path) -> None:
    routes = {
        "/site/9999999.p": FIXTURES / "bestbuy" / "marketplace_seller.html",
    }
    async with mock_vendor_server(routes) as base_url:
        http = GpuwatchHttpClient(timeout=5.0, max_retries=0)
        adapter = BestBuyAdapter(
            product_urls=[f"{base_url}/site/9999999.p"], http=http,
        )
        results = await adapter.check_stock()
        await http.aclose()

    assert len(results) == 1
    sig = ConditionSignals.model_validate(results[0].signals)
    assert not ConditionVerifier().verify(sig).passed


async def test_rejects_open_box_through_verifier() -> None:
    routes = {
        "/site/777.p": FIXTURES / "bestbuy" / "open_box_variant.html",
    }
    async with mock_vendor_server(routes) as base_url:
        http = GpuwatchHttpClient(timeout=5.0, max_retries=0)
        adapter = BestBuyAdapter(
            product_urls=[f"{base_url}/site/777.p"], http=http,
        )
        results = await adapter.check_stock()
        await http.aclose()

    sig = ConditionSignals.model_validate(results[0].signals)
    assert not ConditionVerifier().verify(sig).passed
