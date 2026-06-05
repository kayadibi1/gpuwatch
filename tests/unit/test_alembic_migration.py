"""Verify the Alembic migration produces the same schema as the declarative metadata."""
from __future__ import annotations

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

from gpuwatch.state.db import metadata


@pytest.fixture
def alembic_cfg(tmp_path: Path) -> Config:
    db_path = tmp_path / "mig.db"
    cfg = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    return cfg


def test_alembic_upgrade_head_creates_all_expected_tables(
    alembic_cfg: Config, tmp_path: Path
) -> None:
    command.upgrade(alembic_cfg, "head")
    url = alembic_cfg.get_main_option("sqlalchemy.url")
    assert url is not None
    engine = create_engine(url, future=True)
    insp = inspect(engine)
    tables = set(insp.get_table_names())
    expected = {t.name for t in metadata.tables.values()}
    # alembic_version is added by alembic itself
    assert expected <= tables, f"missing tables after upgrade: {expected - tables}"


def test_alembic_downgrade_base_leaves_only_alembic_version(
    alembic_cfg: Config,
) -> None:
    command.upgrade(alembic_cfg, "head")
    command.downgrade(alembic_cfg, "base")
    url = alembic_cfg.get_main_option("sqlalchemy.url")
    assert url is not None
    engine = create_engine(url, future=True)
    insp = inspect(engine)
    tables = set(insp.get_table_names())
    # After downgrade, only alembic_version remains.
    assert tables <= {"alembic_version"}
