"""Repository pattern over SQLAlchemy Core. Thin, query-only abstraction."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import desc, insert, select, update
from sqlalchemy.engine import Engine

from gpuwatch.core.types import AttemptState
from gpuwatch.state.db import (
    listings_t,
    notifications_t,
    observations_t,
    purchase_attempts_t,
)
from gpuwatch.state.models import Listing, NotificationRow, Observation, PurchaseAttempt


class Repo:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    # ── listings ────────────────────────────────────────────────────────
    def upsert_listing(self, listing: Listing) -> int:
        with self._engine.begin() as conn:
            existing = conn.execute(
                select(listings_t.c.id).where(
                    (listings_t.c.vendor == listing.vendor)
                    & (listings_t.c.vendor_sku == listing.vendor_sku)
                )
            ).first()
            if existing:
                conn.execute(
                    update(listings_t)
                    .where(listings_t.c.id == existing[0])
                    .values(
                        url=listing.url,
                        title=listing.title,
                        brand=listing.brand,
                        model=listing.model,
                        match_tier=listing.match_tier,
                        last_seen=listing.last_seen,
                    )
                )
                return int(existing[0])
            result = conn.execute(
                insert(listings_t).values(**listing.model_dump(exclude={"id"}))
            )
            return int(result.inserted_primary_key[0])

    def get_listing(self, listing_id: int) -> Listing | None:
        with self._engine.connect() as conn:
            row = conn.execute(
                select(listings_t).where(listings_t.c.id == listing_id)
            ).mappings().first()
        return Listing(**dict(row)) if row else None

    # ── observations ────────────────────────────────────────────────────
    def record_observation(self, obs: Observation) -> int:
        with self._engine.begin() as conn:
            result = conn.execute(
                insert(observations_t).values(**obs.model_dump(exclude={"id"}))
            )
            return int(result.inserted_primary_key[0])

    def recent_observations(self, listing_id: int, limit: int = 20) -> list[Observation]:
        with self._engine.connect() as conn:
            rows = conn.execute(
                select(observations_t)
                .where(observations_t.c.listing_id == listing_id)
                .order_by(desc(observations_t.c.ts))
                .limit(limit)
            ).mappings().all()
        return [Observation(**dict(r)) for r in rows]

    # ── purchase attempts ───────────────────────────────────────────────
    def insert_attempt(self, attempt: PurchaseAttempt) -> int:
        with self._engine.begin() as conn:
            payload = attempt.model_dump(exclude={"id"})
            payload["state"] = attempt.state.value
            result = conn.execute(insert(purchase_attempts_t).values(**payload))
            return int(result.inserted_primary_key[0])

    def update_attempt_state(
        self,
        attempt_id: int,
        new_state: AttemptState,
        **fields: object,
    ) -> None:
        with self._engine.begin() as conn:
            conn.execute(
                update(purchase_attempts_t)
                .where(purchase_attempts_t.c.id == attempt_id)
                .values(
                    state=new_state.value,
                    last_state_at=datetime.now(UTC),
                    **fields,
                )
            )

    def get_attempt(self, attempt_id: int) -> PurchaseAttempt:
        with self._engine.connect() as conn:
            row = conn.execute(
                select(purchase_attempts_t)
                .where(purchase_attempts_t.c.id == attempt_id)
            ).mappings().first()
        if row is None:
            raise KeyError(f"no purchase_attempt with id={attempt_id}")
        data = dict(row)
        data["state"] = AttemptState(data["state"])
        return PurchaseAttempt(**data)

    def purchase_history_window(
        self,
        window_hours: int,
        now: datetime,
    ) -> list[PurchaseAttempt]:
        start = now - timedelta(hours=window_hours)
        with self._engine.connect() as conn:
            rows = conn.execute(
                select(purchase_attempts_t).where(
                    purchase_attempts_t.c.started_at >= start
                )
            ).mappings().all()
        out: list[PurchaseAttempt] = []
        for r in rows:
            data = dict(r)
            data["state"] = AttemptState(data["state"])
            out.append(PurchaseAttempt(**data))
        return out

    # ── notifications ───────────────────────────────────────────────────
    def record_notification(self, row: NotificationRow) -> bool:
        """Record a notification. Returns True if newly inserted, False if
        the (channel, dedup_key) was already present."""
        from sqlalchemy.exc import IntegrityError
        with self._engine.begin() as conn:
            try:
                conn.execute(
                    insert(notifications_t).values(**row.model_dump(exclude={"id"}))
                )
                return True
            except IntegrityError:
                return False
