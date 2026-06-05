"""initial schema

Revision ID: 0001
Revises:
Create Date: 2026-04-19
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "listings",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("vendor", sa.String, nullable=False),
        sa.Column("vendor_sku", sa.String, nullable=False),
        sa.Column("url", sa.Text, nullable=False),
        sa.Column("title", sa.Text, nullable=False),
        sa.Column("brand", sa.String),
        sa.Column("model", sa.String),
        sa.Column("match_tier", sa.Integer, nullable=False),
        sa.Column("first_seen", sa.DateTime, nullable=False),
        sa.Column("last_seen", sa.DateTime, nullable=False),
        sa.UniqueConstraint("vendor", "vendor_sku", name="uq_listings_vendor_sku"),
    )
    op.create_index("idx_listings_vendor_seen", "listings", ["vendor", "last_seen"])

    op.create_table(
        "observations",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("listing_id", sa.Integer, sa.ForeignKey("listings.id"), nullable=False),
        sa.Column("ts", sa.DateTime, nullable=False),
        sa.Column("price_cents", sa.Integer),
        sa.Column("in_stock", sa.Boolean, nullable=False),
        sa.Column("condition", sa.String, nullable=False),
        sa.Column("seller_raw", sa.Text),
        sa.Column("signals_json", sa.Text, nullable=False),
        sa.Column("parse_method", sa.String, nullable=False),
    )
    op.create_index("idx_obs_listing_ts", "observations", ["listing_id", "ts"])

    op.create_table(
        "purchase_attempts",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("listing_id", sa.Integer, sa.ForeignKey("listings.id"), nullable=False),
        sa.Column("vendor", sa.String, nullable=False),
        sa.Column("state", sa.String, nullable=False),
        sa.Column("started_at", sa.DateTime, nullable=False),
        sa.Column("last_state_at", sa.DateTime, nullable=False),
        sa.Column("expected_total", sa.Integer, nullable=False),
        sa.Column("final_total", sa.Integer),
        sa.Column("quantity", sa.Integer, nullable=False, server_default="1"),
        sa.Column("card_last4", sa.String),
        sa.Column("ship_zip", sa.String),
        sa.Column("order_number", sa.String),
        sa.Column("failure_reason", sa.Text),
        sa.Column("manual_cleared_at", sa.DateTime),
        sa.Column("screenshot_path", sa.Text),
    )
    op.create_index("idx_attempts_vendor_started", "purchase_attempts", ["vendor", "started_at"])
    op.create_index("idx_attempts_state", "purchase_attempts", ["state"])

    op.create_table(
        "confirmation_tokens",
        sa.Column("jti", sa.String, primary_key=True),
        sa.Column("attempt_id", sa.Integer, sa.ForeignKey("purchase_attempts.id"), nullable=False),
        sa.Column("minted_at", sa.DateTime, nullable=False),
        sa.Column("expires_at", sa.DateTime, nullable=False),
        sa.Column("consumed_at", sa.DateTime),
        sa.Column("result", sa.String),
    )

    op.create_table(
        "notifications",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("channel", sa.String, nullable=False),
        sa.Column("kind", sa.String, nullable=False),
        sa.Column("dedup_key", sa.String, nullable=False),
        sa.Column("sent_at", sa.DateTime, nullable=False),
        sa.Column("payload_hash", sa.String, nullable=False),
        sa.Column("delivered", sa.Boolean, nullable=False),
        sa.UniqueConstraint("channel", "dedup_key", name="uq_notifications_dedup"),
    )

    op.create_table(
        "order_watches",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("attempt_id", sa.Integer, sa.ForeignKey("purchase_attempts.id"), nullable=False),
        sa.Column("vendor", sa.String, nullable=False),
        sa.Column("order_number", sa.String, nullable=False),
        sa.Column("status", sa.String, nullable=False),
        sa.Column("last_checked", sa.DateTime, nullable=False),
        sa.Column("polling_active", sa.Boolean, nullable=False, server_default="1"),
        sa.UniqueConstraint("vendor", "order_number", name="uq_order_watches"),
    )

    op.create_table(
        "vendor_sessions",
        sa.Column("vendor", sa.String, primary_key=True),
        sa.Column("last_auth_check", sa.DateTime, nullable=False),
        sa.Column("authenticated", sa.Boolean, nullable=False),
        sa.Column("profile_path", sa.Text, nullable=False),
    )


def downgrade() -> None:
    op.drop_table("vendor_sessions")
    op.drop_table("order_watches")
    op.drop_table("notifications")
    op.drop_table("confirmation_tokens")
    op.drop_index("idx_attempts_state", table_name="purchase_attempts")
    op.drop_index("idx_attempts_vendor_started", table_name="purchase_attempts")
    op.drop_table("purchase_attempts")
    op.drop_index("idx_obs_listing_ts", table_name="observations")
    op.drop_table("observations")
    op.drop_index("idx_listings_vendor_seen", table_name="listings")
    op.drop_table("listings")
