from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from gpuwatch.core.types import AttemptState
from gpuwatch.post_purchase.order_watcher import OrderWatcher
from gpuwatch.state.db import open_db
from gpuwatch.state.models import Listing, PurchaseAttempt
from gpuwatch.state.repo import Repo


@pytest.fixture
def repo(tmp_path: Path) -> Repo:
    return Repo(open_db(tmp_path / "o.db", passphrase=None))


def _seed_succeeded(repo: Repo) -> int:
    now = datetime.now(UTC)
    lid = repo.upsert_listing(Listing(
        vendor="bestbuy", vendor_sku="s", url="u", title="t",
        brand=None, model=None, match_tier=1, first_seen=now, last_seen=now,
    ))
    aid = repo.insert_attempt(PurchaseAttempt(
        listing_id=lid, vendor="bestbuy", state=AttemptState.SUCCEEDED,
        started_at=now, last_state_at=now, expected_total=199_999, quantity=1,
        order_number="ORD-1",
    ))
    return aid


async def test_watcher_registers_watch_on_success(repo: Repo) -> None:
    aid = _seed_succeeded(repo)

    async def fake_status_fn(order_number: str) -> str:
        return "placed"

    w = OrderWatcher(repo=repo, status_fns={"bestbuy": fake_status_fn})
    await w.on_purchase_success(attempt_id=aid, vendor="bestbuy", order_number="ORD-1")
    watches = w.list_active_watches()
    assert len(watches) == 1
    assert watches[0].order_number == "ORD-1"


async def test_poll_once_updates_status_and_emits_change(repo: Repo) -> None:
    aid = _seed_succeeded(repo)

    status = {"val": "placed"}

    async def fake_status_fn(order_number: str) -> str:
        return status["val"]

    changes: list[tuple[str, str]] = []

    async def on_change(order_number: str, new_status: str) -> None:
        changes.append((order_number, new_status))

    w = OrderWatcher(
        repo=repo, status_fns={"bestbuy": fake_status_fn},
        on_status_change=on_change,
    )
    await w.on_purchase_success(attempt_id=aid, vendor="bestbuy", order_number="ORD-1")
    await w.poll_once()
    # First poll: status matches 'placed' (seeded), no change.
    assert changes == []

    status["val"] = "cancelled"
    await w.poll_once()
    assert ("ORD-1", "cancelled") in changes


async def test_cancelled_resume_signals_scheduler(repo: Repo) -> None:
    aid = _seed_succeeded(repo)
    resumed: list[bool] = []

    async def fake_status_fn(order_number: str) -> str:
        return "cancelled"

    async def on_change(order_number: str, new_status: str) -> None:
        if new_status in ("cancelled", "unable_to_fulfill"):
            resumed.append(True)

    w = OrderWatcher(
        repo=repo, status_fns={"bestbuy": fake_status_fn},
        on_status_change=on_change,
    )
    await w.on_purchase_success(attempt_id=aid, vendor="bestbuy", order_number="ORD-1")
    await w.poll_once()
    assert resumed == [True]


async def test_delivered_retires_watch(repo: Repo) -> None:
    aid = _seed_succeeded(repo)

    async def fake_status_fn(order_number: str) -> str:
        return "delivered"

    w = OrderWatcher(repo=repo, status_fns={"bestbuy": fake_status_fn})
    await w.on_purchase_success(attempt_id=aid, vendor="bestbuy", order_number="ORD-1")
    await w.poll_once()
    watches = w.list_active_watches()
    # Still present but marked inactive.
    assert all(not w.polling_active for w in watches) or watches == []
