from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from gpuwatch.core.types import AttemptState, Condition
from gpuwatch.observability.daily_summary import write_daily_summary
from gpuwatch.state.db import open_db
from gpuwatch.state.models import Listing, Observation, PurchaseAttempt
from gpuwatch.state.repo import Repo


@pytest.fixture
def repo_with_data(tmp_path: Path) -> Repo:
    engine = open_db(tmp_path / "ds.db", passphrase=None)
    repo = Repo(engine)
    now = datetime.now(UTC)
    lid = repo.upsert_listing(Listing(
        vendor="bestbuy", vendor_sku="s", url="u", title="RTX 5090 FE",
        brand="FE", model=None, match_tier=1, first_seen=now, last_seen=now,
    ))
    repo.record_observation(Observation(
        listing_id=lid, ts=now - timedelta(hours=2),
        price_cents=199_999, in_stock=True, condition=Condition.NEW_FIRST_PARTY,
        signals_json="{}", parse_method="json-ld",
    ))
    repo.insert_attempt(PurchaseAttempt(
        listing_id=lid, vendor="bestbuy", state=AttemptState.ABANDONED,
        started_at=now - timedelta(hours=1),
        last_state_at=now - timedelta(hours=1),
        expected_total=199_999, quantity=1,
        failure_reason="dry-run",
    ))
    return repo


def test_daily_summary_writes_markdown(repo_with_data: Repo, tmp_path: Path) -> None:
    out_dir = tmp_path / "logs"
    now = datetime.now(UTC)
    path = write_daily_summary(repo=repo_with_data, out_dir=out_dir, now=now)
    assert path.exists()
    text = path.read_text(encoding="utf-8")
    assert "gpuwatch daily summary" in text.lower()
    assert "bestbuy" in text.lower()
    assert "abandoned" in text.lower()
    assert "199.99" in text or "1999.99" in text or "1,999.99" in text


def test_daily_summary_empty_window(tmp_path: Path) -> None:
    engine = open_db(tmp_path / "e.db", passphrase=None)
    repo = Repo(engine)
    out_dir = tmp_path / "logs"
    now = datetime.now(UTC)
    path = write_daily_summary(repo=repo, out_dir=out_dir, now=now)
    assert path.exists()
    text = path.read_text(encoding="utf-8")
    assert "no activity" in text.lower() or "0 " in text
