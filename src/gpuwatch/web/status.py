"""Dashboard data queries. Reads the SQLite state DB for vendor/alert status."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

from sqlalchemy import desc, select

from gpuwatch.state.db import listings_t, notifications_t, observations_t, purchase_attempts_t
from gpuwatch.state.repo import Repo

HealthLevel = Literal["healthy", "degraded", "broken", "idle"]


@dataclass(frozen=True, slots=True)
class VendorStatus:
    vendor: str
    enabled: bool
    fetcher: str
    url_count: int
    last_poll: datetime | None
    last_n_results: int | None
    observations_24h: int
    in_stock_24h: int
    near_miss_24h: int
    health: HealthLevel
    health_reason: str
    next_poll_hint: str


@dataclass(frozen=True, slots=True)
class RecentAlert:
    channel: str
    kind: str
    dedup_key: str
    sent_at: datetime
    delivered: bool


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt


def _format_next_poll(
    *, last_poll: datetime | None, now: datetime, max_poll_seconds: int,
) -> str:
    """Approximate next-poll hint derived from the latest observation ts.

    We can't peek into APScheduler from another process, so we synthesize:
    if the last poll was recent (within max_poll_seconds) the next one is
    likely imminent; otherwise the scheduler is either idle or not running.
    """
    last = _as_utc(last_poll)
    if last is None:
        return "idle (never polled)"
    age = (now - last).total_seconds()
    if age < max_poll_seconds:
        remaining = int(max_poll_seconds - age)
        return f"next: ~{max(remaining, 1)}s"
    minutes = int(age // 60)
    if minutes <= 0:
        return f"idle (last poll {int(age)}s ago)"
    return f"idle (last poll {minutes}m ago)"


def _compute_health(
    *,
    enabled: bool,
    url_count: int,
    daemon_running: bool,
    last_poll: datetime | None,
    now: datetime,
    max_poll_seconds: int,
    obs_1h: int,
    obs_15m: int,
    in_stock_6h: int,
    vendor_error_1h: int,
    near_miss_condition_ever: int,
    in_stock_ever: int,
) -> tuple[HealthLevel, str]:
    """See app.py / README section 2 for the truth table."""
    if not enabled or url_count == 0:
        return "idle", "vendor disabled or no URLs configured"
    if not daemon_running:
        return "idle", "daemon not running"
    # Broken: recent vendor errors or stale while daemon up.
    if vendor_error_1h > 0:
        return "broken", f"{vendor_error_1h} fetch error(s) in last hour"
    last = _as_utc(last_poll)
    if last is None:
        return "broken", "no observations yet"
    age = (now - last).total_seconds()
    if age > 15 * 60:
        return "broken", f"no observations in {int(age//60)}m"
    # Degraded: scraping works but parser/match seems off.
    if age > 2 * max_poll_seconds:
        return "degraded", f"polling is slow ({int(age)}s since last obs)"
    # Degraded: near_miss_condition ever but never in_stock.
    if near_miss_condition_ever > 0 and in_stock_ever == 0:
        return (
            "degraded",
            "condition mismatches only — parser sees product but never first-party stock",
        )
    # Degraded: parse consistently 0 results (page loads, parser empty).
    # Proxy: zero positive obs in last hour AND zero in_stock in last 6h.
    if obs_1h == 0 and in_stock_6h == 0:
        # we know we *have* a last poll within 2x, so parser's running but empty
        return "degraded", "parser returns no products"
    # Healthy threshold: polling within 2x cadence, at least 1 obs in last hour.
    if age <= 2 * max_poll_seconds and obs_1h >= 1:
        return "healthy", "polling and parsing normally"
    return "degraded", "activity below healthy threshold"


def vendor_status(
    repo: Repo,
    *,
    vendor: str,
    enabled: bool,
    fetcher: str,
    url_count: int,
    daemon_running: bool = False,
    max_poll_seconds: int = 180,
) -> VendorStatus:
    engine = repo._engine  # noqa: SLF001
    now = datetime.now(UTC)
    window_24h = now - timedelta(hours=24)
    window_6h = now - timedelta(hours=6)
    window_1h = now - timedelta(hours=1)
    window_15m = now - timedelta(minutes=15)

    with engine.connect() as conn:
        last_obs = conn.execute(
            select(observations_t.c.ts)
            .join(listings_t, observations_t.c.listing_id == listings_t.c.id)
            .where(listings_t.c.vendor == vendor)
            .order_by(desc(observations_t.c.ts))
            .limit(1)
        ).scalar()
        obs_24h = conn.execute(
            select(observations_t.c.id)
            .join(listings_t, observations_t.c.listing_id == listings_t.c.id)
            .where(listings_t.c.vendor == vendor)
            .where(observations_t.c.ts >= window_24h)
        ).all()
        obs_1h = conn.execute(
            select(observations_t.c.id)
            .join(listings_t, observations_t.c.listing_id == listings_t.c.id)
            .where(listings_t.c.vendor == vendor)
            .where(observations_t.c.ts >= window_1h)
        ).all()
        obs_15m = conn.execute(
            select(observations_t.c.id)
            .join(listings_t, observations_t.c.listing_id == listings_t.c.id)
            .where(listings_t.c.vendor == vendor)
            .where(observations_t.c.ts >= window_15m)
        ).all()
        in_stock_24h = conn.execute(
            select(observations_t.c.id)
            .join(listings_t, observations_t.c.listing_id == listings_t.c.id)
            .where(listings_t.c.vendor == vendor)
            .where(observations_t.c.ts >= window_24h)
            .where(observations_t.c.in_stock == True)  # noqa: E712
        ).all()
        in_stock_6h = conn.execute(
            select(observations_t.c.id)
            .join(listings_t, observations_t.c.listing_id == listings_t.c.id)
            .where(listings_t.c.vendor == vendor)
            .where(observations_t.c.ts >= window_6h)
            .where(observations_t.c.in_stock == True)  # noqa: E712
        ).all()
        in_stock_ever = conn.execute(
            select(observations_t.c.id)
            .join(listings_t, observations_t.c.listing_id == listings_t.c.id)
            .where(listings_t.c.vendor == vendor)
            .where(observations_t.c.in_stock == True)  # noqa: E712
            .limit(1)
        ).all()
        near_miss_24h = conn.execute(
            select(notifications_t.c.id)
            .where(notifications_t.c.sent_at >= window_24h)
            .where(notifications_t.c.dedup_key.like(f"%{vendor}%"))
            .where(notifications_t.c.kind.like("near_miss%"))
        ).all()
        near_miss_condition_ever = conn.execute(
            select(notifications_t.c.id)
            .where(notifications_t.c.dedup_key.like(f"%{vendor}%"))
            .where(notifications_t.c.kind == "near_miss_condition")
            .limit(1)
        ).all()
        vendor_error_1h = conn.execute(
            select(notifications_t.c.id)
            .where(notifications_t.c.sent_at >= window_1h)
            .where(notifications_t.c.dedup_key.like(f"%{vendor}%"))
            .where(notifications_t.c.kind == "vendor_error")
        ).all()

    health, health_reason = _compute_health(
        enabled=enabled,
        url_count=url_count,
        daemon_running=daemon_running,
        last_poll=last_obs,
        now=now,
        max_poll_seconds=max_poll_seconds,
        obs_1h=len(obs_1h),
        obs_15m=len(obs_15m),
        in_stock_6h=len(in_stock_6h),
        vendor_error_1h=len(vendor_error_1h),
        near_miss_condition_ever=len(near_miss_condition_ever),
        in_stock_ever=len(in_stock_ever),
    )
    next_poll_hint = _format_next_poll(
        last_poll=last_obs, now=now, max_poll_seconds=max_poll_seconds,
    )

    return VendorStatus(
        vendor=vendor,
        enabled=enabled,
        fetcher=fetcher,
        url_count=url_count,
        last_poll=last_obs,
        last_n_results=None,
        observations_24h=len(obs_24h),
        in_stock_24h=len(in_stock_24h),
        near_miss_24h=len(near_miss_24h),
        health=health,
        health_reason=health_reason,
        next_poll_hint=next_poll_hint,
    )


def vendor_health(
    repo: Repo,
    *,
    vendor: str,
    enabled: bool,
    url_count: int,
    daemon_running: bool,
    max_poll_seconds: int = 180,
) -> tuple[HealthLevel, str]:
    """Standalone health computation (thin wrapper over vendor_status).

    Exposed for unit tests and callers that don't need the full status dict.
    """
    vs = vendor_status(
        repo,
        vendor=vendor,
        enabled=enabled,
        fetcher="http",
        url_count=url_count,
        daemon_running=daemon_running,
        max_poll_seconds=max_poll_seconds,
    )
    return vs.health, vs.health_reason


def recent_alerts(repo: Repo, limit: int = 20) -> list[RecentAlert]:
    engine = repo._engine  # noqa: SLF001
    with engine.connect() as conn:
        rows = conn.execute(
            select(notifications_t).order_by(desc(notifications_t.c.sent_at)).limit(limit)
        ).mappings().all()
    return [
        RecentAlert(
            channel=r["channel"],
            kind=r["kind"],
            dedup_key=r["dedup_key"],
            sent_at=r["sent_at"],
            delivered=bool(r["delivered"]),
        )
        for r in rows
    ]
