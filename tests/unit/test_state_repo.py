from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from gpuwatch.core.types import AttemptState, Condition
from gpuwatch.state.db import open_db
from gpuwatch.state.models import Listing, Observation, PurchaseAttempt
from gpuwatch.state.repo import Repo


@pytest.fixture
def repo(tmp_path: Path) -> Repo:
    # Tests use an unencrypted sqlite DB via a special dev passphrase.
    # Production requires SQLCipher-encrypted storage via keyring passphrase.
    db_path = tmp_path / "test.db"
    engine = open_db(db_path, passphrase=None)  # None -> plain sqlite for tests
    return Repo(engine)


def test_insert_and_fetch_listing(repo: Repo) -> None:
    listing = Listing(
        vendor="bestbuy",
        vendor_sku="sku-1",
        url="https://bestbuy.com/site/x.p",
        title="RTX 5090 FE",
        brand="FE",
        model="FE",
        match_tier=1,
        first_seen=datetime.now(UTC),
        last_seen=datetime.now(UTC),
    )
    listing_id = repo.upsert_listing(listing)
    got = repo.get_listing(listing_id)
    assert got is not None
    assert got.vendor == "bestbuy"


def test_upsert_listing_is_idempotent(repo: Repo) -> None:
    now = datetime.now(UTC)
    listing = Listing(
        vendor="bestbuy", vendor_sku="sku-2", url="u", title="t",
        brand=None, model=None, match_tier=2,
        first_seen=now, last_seen=now,
    )
    id1 = repo.upsert_listing(listing)
    id2 = repo.upsert_listing(listing)
    assert id1 == id2


def test_record_observation_and_query(repo: Repo) -> None:
    now = datetime.now(UTC)
    listing = Listing(
        vendor="newegg", vendor_sku="n-1", url="u", title="t",
        brand="ASUS", model="TUF", match_tier=2,
        first_seen=now, last_seen=now,
    )
    listing_id = repo.upsert_listing(listing)
    obs = Observation(
        listing_id=listing_id, ts=now, price_cents=199_900,
        in_stock=True, condition=Condition.NEW_FIRST_PARTY,
        seller_raw="Newegg", signals_json="{}", parse_method="json-ld",
    )
    repo.record_observation(obs)
    obs_list = repo.recent_observations(listing_id, limit=10)
    assert len(obs_list) == 1


def test_purchase_attempt_lifecycle(repo: Repo) -> None:
    now = datetime.now(UTC)
    listing = Listing(
        vendor="bestbuy", vendor_sku="sku-3", url="u", title="t",
        brand=None, model=None, match_tier=1,
        first_seen=now, last_seen=now,
    )
    listing_id = repo.upsert_listing(listing)

    attempt_id = repo.insert_attempt(
        PurchaseAttempt(
            listing_id=listing_id, vendor="bestbuy",
            state=AttemptState.ATTEMPTING, started_at=now, last_state_at=now,
            expected_total=199_900, quantity=1,
        )
    )
    repo.update_attempt_state(attempt_id, AttemptState.IN_CART)
    got = repo.get_attempt(attempt_id)
    assert got.state is AttemptState.IN_CART


def test_purchases_in_24h_counts_correctly(repo: Repo) -> None:
    from datetime import timedelta
    now = datetime.now(UTC)
    listing = Listing(
        vendor="bestbuy", vendor_sku="sku-4", url="u", title="t",
        brand=None, model=None, match_tier=1,
        first_seen=now, last_seen=now,
    )
    lid = repo.upsert_listing(listing)

    # Two old (outside window) + one succeeded + one abandoned.
    for state, offset in [
        (AttemptState.SUCCEEDED, timedelta(hours=30)),
        (AttemptState.SUCCEEDED, timedelta(hours=3)),
        (AttemptState.ABANDONED, timedelta(hours=1)),
        (AttemptState.FAILED, timedelta(minutes=5)),
    ]:
        repo.insert_attempt(
            PurchaseAttempt(
                listing_id=lid, vendor="bestbuy", state=state,
                started_at=now - offset, last_state_at=now - offset,
                expected_total=199_900, quantity=1,
            )
        )

    items = repo.purchase_history_window(window_hours=24, now=now)
    # Only the 3h-old SUCCEEDED counts toward the cap.
    counted = [i for i in items if i.state is AttemptState.SUCCEEDED]
    assert len(counted) == 1
