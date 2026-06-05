"""Pydantic models for DB rows. Thin; the DB layer uses SQLAlchemy Core,
not the ORM, so these are just shape-holders."""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict

from gpuwatch.core.types import AttemptState, Condition


class _Base(BaseModel):
    model_config = ConfigDict(frozen=False, arbitrary_types_allowed=True)


class Listing(_Base):
    id: int | None = None
    vendor: str
    vendor_sku: str
    url: str
    title: str
    brand: str | None = None
    model: str | None = None
    match_tier: int
    first_seen: datetime
    last_seen: datetime


class Observation(_Base):
    id: int | None = None
    listing_id: int
    ts: datetime
    price_cents: int | None
    in_stock: bool
    condition: Condition
    seller_raw: str | None = None
    signals_json: str
    parse_method: str


class PurchaseAttempt(_Base):
    id: int | None = None
    listing_id: int
    vendor: str
    state: AttemptState
    started_at: datetime
    last_state_at: datetime
    expected_total: int
    final_total: int | None = None
    quantity: int = 1
    card_last4: str | None = None
    card_exp_month: int | None = None
    card_exp_year: int | None = None
    card_brand: str | None = None
    ship_name: str | None = None
    ship_street_number: str | None = None
    ship_zip: str | None = None
    order_number: str | None = None
    failure_reason: str | None = None
    manual_cleared_at: datetime | None = None
    screenshot_path: str | None = None


class ConfirmationTokenRow(_Base):
    jti: str
    attempt_id: int
    minted_at: datetime
    expires_at: datetime
    consumed_at: datetime | None = None
    result: str | None = None


class NotificationRow(_Base):
    id: int | None = None
    channel: str
    kind: str
    dedup_key: str
    sent_at: datetime
    payload_hash: str
    delivered: bool


class OrderWatchRow(_Base):
    id: int | None = None
    attempt_id: int
    vendor: str
    order_number: str
    status: str
    last_checked: datetime
    polling_active: bool = True


class VendorSessionRow(_Base):
    vendor: str
    last_auth_check: datetime
    authenticated: bool
    profile_path: str
