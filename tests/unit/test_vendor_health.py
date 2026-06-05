"""vendor_health returns the correct level for simulated DB state combos."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from gpuwatch.core.types import Condition
from gpuwatch.state.db import open_db
from gpuwatch.state.models import Listing, NotificationRow, Observation
from gpuwatch.state.repo import Repo
from gpuwatch.web.status import vendor_health, vendor_status


@pytest.fixture
def repo(tmp_path: Path) -> Repo:
    return Repo(open_db(tmp_path / "h.db", passphrase=None))


def _seed_observation(
    repo: Repo, *, vendor: str, ts: datetime, in_stock: bool = False,
    sku: str = "sku1",
) -> None:
    lid = repo.upsert_listing(Listing(
        vendor=vendor, vendor_sku=sku, url="https://x", title="t",
        match_tier=0, first_seen=ts, last_seen=ts,
    ))
    repo.record_observation(Observation(
        listing_id=lid, ts=ts, price_cents=1999_99, in_stock=in_stock,
        condition=Condition.NEW_FIRST_PARTY, signals_json="{}",
        parse_method="test",
    ))


def _seed_notification(
    repo: Repo, *, vendor: str, kind: str, ts: datetime, idx: int = 0,
) -> None:
    repo.record_notification(NotificationRow(
        channel="telegram", kind=kind,
        dedup_key=f"{kind}:{vendor}:{ts:%Y-%m-%d-%H-%M-%S}-{idx}",
        sent_at=ts, payload_hash="h" * 32, delivered=True,
    ))


def test_idle_when_disabled(repo: Repo) -> None:
    level, _ = vendor_health(
        repo, vendor="newegg", enabled=False, url_count=3, daemon_running=True,
    )
    assert level == "idle"


def test_idle_when_no_urls(repo: Repo) -> None:
    level, _ = vendor_health(
        repo, vendor="newegg", enabled=True, url_count=0, daemon_running=True,
    )
    assert level == "idle"


def test_idle_when_daemon_not_running(repo: Repo) -> None:
    level, _ = vendor_health(
        repo, vendor="newegg", enabled=True, url_count=2, daemon_running=False,
    )
    assert level == "idle"


def test_healthy_recent_polls_with_in_stock(repo: Repo) -> None:
    now = datetime.now(UTC)
    # Poll 30s ago, in-stock seen in last 6h.
    _seed_observation(repo, vendor="newegg", ts=now - timedelta(seconds=30), in_stock=True)
    level, _ = vendor_health(
        repo, vendor="newegg", enabled=True, url_count=1, daemon_running=True,
        max_poll_seconds=180,
    )
    assert level == "healthy"


def test_broken_when_vendor_error_in_last_hour(repo: Repo) -> None:
    now = datetime.now(UTC)
    _seed_observation(repo, vendor="newegg", ts=now - timedelta(seconds=30))
    _seed_notification(repo, vendor="newegg", kind="vendor_error", ts=now - timedelta(minutes=5))
    level, _ = vendor_health(
        repo, vendor="newegg", enabled=True, url_count=1, daemon_running=True,
    )
    assert level == "broken"


def test_broken_when_no_recent_obs_while_daemon_running(repo: Repo) -> None:
    now = datetime.now(UTC)
    # Last obs 30min ago -> older than 15min threshold.
    _seed_observation(repo, vendor="newegg", ts=now - timedelta(minutes=30))
    level, _ = vendor_health(
        repo, vendor="newegg", enabled=True, url_count=1, daemon_running=True,
    )
    assert level == "broken"


def test_degraded_condition_mismatch_pattern(repo: Repo) -> None:
    now = datetime.now(UTC)
    # Active polling, but every match fails the condition verifier: many
    # near_miss_condition notifications, zero successful in_stock obs.
    _seed_observation(repo, vendor="newegg", ts=now - timedelta(seconds=10), in_stock=False)
    _seed_notification(
        repo, vendor="newegg", kind="near_miss_condition",
        ts=now - timedelta(minutes=5),
    )
    level, reason = vendor_health(
        repo, vendor="newegg", enabled=True, url_count=1, daemon_running=True,
    )
    assert level == "degraded"
    assert "condition" in reason.lower() or "parser" in reason.lower()


def test_vendor_status_sets_fields(repo: Repo) -> None:
    now = datetime.now(UTC)
    _seed_observation(repo, vendor="bestbuy", ts=now - timedelta(seconds=30), in_stock=True)
    vs = vendor_status(
        repo, vendor="bestbuy", enabled=True, fetcher="http", url_count=2,
        daemon_running=True, max_poll_seconds=180,
    )
    assert vs.vendor == "bestbuy"
    assert vs.enabled is True
    assert vs.url_count == 2
    assert vs.health == "healthy"
    assert vs.next_poll_hint.startswith("next:")
