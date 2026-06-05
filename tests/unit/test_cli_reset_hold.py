from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from click.testing import CliRunner

from gpuwatch.cli import cli
from gpuwatch.core.types import AttemptState
from gpuwatch.state.db import open_db
from gpuwatch.state.models import Listing, PurchaseAttempt
from gpuwatch.state.repo import Repo


def _seed_unknown(tmp_path: Path) -> tuple[Path, int]:
    db = tmp_path / "h.db"
    engine = open_db(db, passphrase=None)
    repo = Repo(engine)
    now = datetime.now(UTC)
    lid = repo.upsert_listing(Listing(
        vendor="bestbuy", vendor_sku="s", url="u", title="t",
        brand=None, model=None, match_tier=2, first_seen=now, last_seen=now,
    ))
    aid = repo.insert_attempt(PurchaseAttempt(
        listing_id=lid, vendor="bestbuy", state=AttemptState.UNKNOWN,
        started_at=now, last_state_at=now, expected_total=199_999, quantity=1,
        failure_reason="simulated",
    ))
    return db, aid


def test_reset_hold_requires_confirm_flag(tmp_path: Path) -> None:
    db, aid = _seed_unknown(tmp_path)
    runner = CliRunner()
    r = runner.invoke(cli, ["reset-hold", "--attempt-id", str(aid),
                             "--db-path", str(db)])
    assert r.exit_code != 0
    assert "confirm-no-duplicate" in r.output.lower() or "confirm_no_duplicate" in r.output.lower()


def test_reset_hold_clears_unknown(tmp_path: Path) -> None:
    db, aid = _seed_unknown(tmp_path)
    runner = CliRunner()
    r = runner.invoke(cli, [
        "reset-hold", "--attempt-id", str(aid),
        "--confirm-no-duplicate", "--db-path", str(db),
    ])
    assert r.exit_code == 0, r.output
    # Verify: a NEW row was written with manual_cleared_at set, original
    # UNKNOWN row still exists untouched.
    engine = open_db(db, passphrase=None)
    repo = Repo(engine)
    orig = repo.get_attempt(aid)
    assert orig.state is AttemptState.UNKNOWN  # original preserved

    from sqlalchemy import select
    from gpuwatch.state.db import purchase_attempts_t
    with engine.connect() as conn:
        rows = conn.execute(
            select(purchase_attempts_t)
            .where(purchase_attempts_t.c.manual_cleared_at.is_not(None))
        ).mappings().all()
    assert len(rows) == 1


def test_reset_hold_refuses_non_unknown_attempt(tmp_path: Path) -> None:
    db = tmp_path / "x.db"
    engine = open_db(db, passphrase=None)
    repo = Repo(engine)
    now = datetime.now(UTC)
    lid = repo.upsert_listing(Listing(
        vendor="bestbuy", vendor_sku="s", url="u", title="t",
        brand=None, model=None, match_tier=2, first_seen=now, last_seen=now,
    ))
    aid = repo.insert_attempt(PurchaseAttempt(
        listing_id=lid, vendor="bestbuy", state=AttemptState.SUCCEEDED,
        started_at=now, last_state_at=now, expected_total=199_999, quantity=1,
        order_number="X",
    ))
    runner = CliRunner()
    r = runner.invoke(cli, [
        "reset-hold", "--attempt-id", str(aid),
        "--confirm-no-duplicate", "--db-path", str(db),
    ])
    assert r.exit_code != 0
    assert "unknown" in r.output.lower()
