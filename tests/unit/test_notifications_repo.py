from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from gpuwatch.state.db import open_db
from gpuwatch.state.models import NotificationRow
from gpuwatch.state.repo import Repo


@pytest.fixture
def repo(tmp_path: Path) -> Repo:
    engine = open_db(tmp_path / "n.db", passphrase=None)
    return Repo(engine)


def test_record_then_dedup_returns_true(repo: Repo) -> None:
    now = datetime.now(UTC)
    row = NotificationRow(
        channel="telegram", kind="in_stock",
        dedup_key="bestbuy:sku-1:2026-04-19T12",
        sent_at=now, payload_hash="abc", delivered=True,
    )
    assert repo.record_notification(row) is True
    # Same dedup_key again → False (already recorded).
    assert repo.record_notification(row) is False


def test_different_dedup_keys_both_record(repo: Repo) -> None:
    now = datetime.now(UTC)
    assert repo.record_notification(
        NotificationRow(
            channel="telegram", kind="in_stock",
            dedup_key="bestbuy:sku-1:hour-12",
            sent_at=now, payload_hash="a", delivered=True,
        )
    ) is True
    assert repo.record_notification(
        NotificationRow(
            channel="telegram", kind="in_stock",
            dedup_key="bestbuy:sku-1:hour-13",
            sent_at=now, payload_hash="b", delivered=True,
        )
    ) is True


def test_different_channels_bypass_dedup(repo: Repo) -> None:
    """dedup is scoped to (channel, dedup_key) — email and telegram can both
    send the same alert."""
    now = datetime.now(UTC)
    assert repo.record_notification(
        NotificationRow(channel="telegram", kind="x", dedup_key="k",
                        sent_at=now, payload_hash="h", delivered=True)
    ) is True
    assert repo.record_notification(
        NotificationRow(channel="email", kind="x", dedup_key="k",
                        sent_at=now, payload_hash="h", delivered=True)
    ) is True
