"""Post-purchase order-status watcher.

After a purchase reaches SUCCEEDED state, register a watch. Every poll
interval (scheduler-driven in production; `poll_once()` in tests), query
the vendor for current status. Terminal states ('delivered') retire the
watch. 'cancelled' / 'unable_to_fulfill' triggers the on_status_change
callback so the main scheduler can resume polling.
"""
from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime

import structlog
from sqlalchemy import insert, select, update

from gpuwatch.state.db import order_watches_t
from gpuwatch.state.models import OrderWatchRow
from gpuwatch.state.repo import Repo

log = structlog.get_logger(__name__)

StatusFn = Callable[[str], Awaitable[str]]
OnChangeFn = Callable[[str, str], Awaitable[None]]


class OrderWatcher:
    def __init__(
        self,
        *,
        repo: Repo,
        status_fns: dict[str, StatusFn],
        on_status_change: OnChangeFn | None = None,
    ) -> None:
        self._repo = repo
        self._status_fns = status_fns
        self._on_change = on_status_change

    async def on_purchase_success(
        self, *, attempt_id: int, vendor: str, order_number: str,
    ) -> None:
        now = datetime.now(UTC)
        engine = self._repo._engine  # noqa: SLF001
        with engine.begin() as conn:
            existing = conn.execute(
                select(order_watches_t).where(
                    (order_watches_t.c.vendor == vendor)
                    & (order_watches_t.c.order_number == order_number)
                )
            ).first()
            if existing:
                return
            conn.execute(insert(order_watches_t).values(
                attempt_id=attempt_id, vendor=vendor, order_number=order_number,
                status="placed", last_checked=now, polling_active=True,
            ))

    def list_active_watches(self) -> list[OrderWatchRow]:
        engine = self._repo._engine  # noqa: SLF001
        with engine.connect() as conn:
            rows = conn.execute(
                select(order_watches_t).where(order_watches_t.c.polling_active == True)  # noqa: E712
            ).mappings().all()
        return [OrderWatchRow(**dict(r)) for r in rows]

    async def poll_once(self) -> None:
        active = self.list_active_watches()
        for w in active:
            fn = self._status_fns.get(w.vendor)
            if fn is None:
                log.warning("order_watcher.no_status_fn", vendor=w.vendor)
                continue
            try:
                new_status = await fn(w.order_number)
            except Exception as exc:  # noqa: BLE001
                log.warning("order_watcher.status_error", vendor=w.vendor,
                            order_number=w.order_number, error=str(exc))
                continue
            if new_status != w.status:
                await self._apply_change(w, new_status)
            else:
                self._touch(w)

    async def _apply_change(self, w: OrderWatchRow, new_status: str) -> None:
        terminal = new_status in ("delivered", "cancelled", "unable_to_fulfill")
        engine = self._repo._engine  # noqa: SLF001
        with engine.begin() as conn:
            conn.execute(
                update(order_watches_t)
                .where(order_watches_t.c.id == w.id)
                .values(
                    status=new_status,
                    last_checked=datetime.now(UTC),
                    polling_active=not terminal,
                )
            )
        if self._on_change is not None:
            await self._on_change(w.order_number, new_status)

    def _touch(self, w: OrderWatchRow) -> None:
        engine = self._repo._engine  # noqa: SLF001
        with engine.begin() as conn:
            conn.execute(
                update(order_watches_t)
                .where(order_watches_t.c.id == w.id)
                .values(last_checked=datetime.now(UTC))
            )
