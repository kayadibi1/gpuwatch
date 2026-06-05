"""SQLite + optional SQLCipher encryption via pysqlcipher3.

Production: passphrase from keyring (SecretKey.SQLCIPHER_PASSPHRASE).
Tests: pass passphrase=None to use plain sqlite (no encryption).

NOTE (Phase 1 deviation): pysqlcipher3 does not install cleanly on Windows,
so the SQLCipher code path is a placeholder. Phase 2/3 will re-enable it
once a working wheel or C-toolchain install is available. All tests use
the plain-sqlite (passphrase=None) path.
"""
from __future__ import annotations

from pathlib import Path

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    UniqueConstraint,
    create_engine,
    event,
)
from sqlalchemy.engine import Engine

metadata = MetaData()

listings_t = Table(
    "listings", metadata,
    Column("id", Integer, primary_key=True),
    Column("vendor", String, nullable=False),
    Column("vendor_sku", String, nullable=False),
    Column("url", Text, nullable=False),
    Column("title", Text, nullable=False),
    Column("brand", String),
    Column("model", String),
    Column("match_tier", Integer, nullable=False),
    Column("first_seen", DateTime, nullable=False),
    Column("last_seen", DateTime, nullable=False),
    UniqueConstraint("vendor", "vendor_sku", name="uq_listings_vendor_sku"),
)

observations_t = Table(
    "observations", metadata,
    Column("id", Integer, primary_key=True),
    Column("listing_id", Integer, ForeignKey("listings.id"), nullable=False),
    Column("ts", DateTime, nullable=False),
    Column("price_cents", Integer),
    Column("in_stock", Boolean, nullable=False),
    Column("condition", String, nullable=False),
    Column("seller_raw", Text),
    Column("signals_json", Text, nullable=False),
    Column("parse_method", String, nullable=False),
)

purchase_attempts_t = Table(
    "purchase_attempts", metadata,
    Column("id", Integer, primary_key=True),
    Column("listing_id", Integer, ForeignKey("listings.id"), nullable=False),
    Column("vendor", String, nullable=False),
    Column("state", String, nullable=False),
    Column("started_at", DateTime, nullable=False),
    Column("last_state_at", DateTime, nullable=False),
    Column("expected_total", Integer, nullable=False),
    Column("final_total", Integer),
    Column("quantity", Integer, nullable=False, default=1),
    Column("card_last4", String),
    Column("card_exp_month", Integer),
    Column("card_exp_year", Integer),
    Column("card_brand", String),
    Column("ship_name", String),
    Column("ship_street_number", String),
    Column("ship_zip", String),
    Column("order_number", String),
    Column("failure_reason", Text),
    Column("manual_cleared_at", DateTime),
    Column("screenshot_path", Text),
)

confirmation_tokens_t = Table(
    "confirmation_tokens", metadata,
    Column("jti", String, primary_key=True),
    Column("attempt_id", Integer, ForeignKey("purchase_attempts.id"), nullable=False),
    Column("minted_at", DateTime, nullable=False),
    Column("expires_at", DateTime, nullable=False),
    Column("consumed_at", DateTime),
    Column("result", String),
)

notifications_t = Table(
    "notifications", metadata,
    Column("id", Integer, primary_key=True),
    Column("channel", String, nullable=False),
    Column("kind", String, nullable=False),
    Column("dedup_key", String, nullable=False),
    Column("sent_at", DateTime, nullable=False),
    Column("payload_hash", String, nullable=False),
    Column("delivered", Boolean, nullable=False),
    UniqueConstraint("channel", "dedup_key", name="uq_notifications_dedup"),
)

order_watches_t = Table(
    "order_watches", metadata,
    Column("id", Integer, primary_key=True),
    Column("attempt_id", Integer, ForeignKey("purchase_attempts.id"), nullable=False),
    Column("vendor", String, nullable=False),
    Column("order_number", String, nullable=False),
    Column("status", String, nullable=False),
    Column("last_checked", DateTime, nullable=False),
    Column("polling_active", Boolean, nullable=False, default=True),
    UniqueConstraint("vendor", "order_number", name="uq_order_watches"),
)

vendor_sessions_t = Table(
    "vendor_sessions", metadata,
    Column("vendor", String, primary_key=True),
    Column("last_auth_check", DateTime, nullable=False),
    Column("authenticated", Boolean, nullable=False),
    Column("profile_path", Text, nullable=False),
)


def open_db(path: Path, passphrase: str | None) -> Engine:
    """Open a SQLite or SQLCipher database.

    passphrase=None yields a plain sqlite database (for tests only).
    Production callers must always pass a passphrase.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    if passphrase is None:
        url = f"sqlite:///{path}"
        engine = create_engine(url, future=True)
    else:
        # pysqlcipher3 exposes sqlite3-compatible API with PRAGMA key support.
        url = f"sqlite+pysqlcipher://:{passphrase}@/{path}?cipher=aes-256-cfb&kdf_iter=64000"
        engine = create_engine(url, future=True)

    @event.listens_for(engine, "connect")
    def _fk_on(dbapi_conn, _):  # type: ignore[no-untyped-def]
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    # Create tables if not present — migrations will supersede this at runtime.
    metadata.create_all(engine)
    return engine
