"""In-process asyncio event bus + event types.

Events are pydantic models. Handlers are async functions taking an event
and returning None. A handler exception is logged but does not affect
other handlers or subsequent publishes.

`publish()` dispatches handlers concurrently; `drain()` awaits all
pending handler tasks (useful in tests).
"""
from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Literal

import structlog
from pydantic import BaseModel

log = structlog.get_logger(__name__)


class _EventBase(BaseModel):
    """Marker base; not intended for direct subscription."""


class InStockEvent(_EventBase):
    """Detection double-checked and the listing is confirmed in stock."""

    vendor: str
    listing_id: int
    price_cents: int


class CandidateEvent(_EventBase):
    """A listing passed ConditionVerifier + matcher but is not yet in-stock
    (or price above cap, etc.) — surfaced for near-miss notification."""

    vendor: str
    listing_id: int
    reason: str


class PurchaseSuccessEvent(_EventBase):
    attempt_id: int
    vendor: str
    order_number: str
    total_cents: int


class PurchaseFailureEvent(_EventBase):
    attempt_id: int
    vendor: str
    failure_reason: str


class CaptchaEvent(_EventBase):
    vendor: str
    listing_id: int | None = None


class VendorErrorEvent(_EventBase):
    vendor: str
    kind: str
    message: str


class ConfirmationRequiredEvent(_EventBase):
    """Checkout reached order-review; user must confirm within 120s."""

    attempt_id: int
    vendor: str
    screenshot_path: str
    total_cents: int
    card_last4: str
    ship_zip: str
    signed_token: str  # serialized ConfirmedPurchaseToken blob (for callback_data)


class ConfirmationDecidedEvent(_EventBase):
    attempt_id: int
    decision: Literal["confirm", "cancel", "timeout"]
    decided_by: str  # e.g. "telegram:button" | "email:reply" | "system:timeout"


Handler = Callable[[_EventBase], Awaitable[None]]


class EventBus:
    def __init__(self) -> None:
        self._handlers: dict[type[_EventBase], list[Handler]] = {}
        self._tasks: set[asyncio.Task[None]] = set()

    def subscribe(self, event_type: type[_EventBase], handler: Handler) -> None:
        self._handlers.setdefault(event_type, []).append(handler)

    async def publish(self, event: _EventBase) -> None:
        handlers = self._handlers.get(type(event), [])
        for h in handlers:
            task = asyncio.create_task(self._run(h, event))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)

    async def drain(self) -> None:
        """Wait for all in-flight handler tasks to finish."""
        while self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)

    async def _run(self, handler: Handler, event: _EventBase) -> None:
        try:
            await handler(event)
        except Exception as exc:  # noqa: BLE001
            log.warning(
                "event_bus.handler_error",
                handler=getattr(handler, "__qualname__", str(handler)),
                event_type=type(event).__name__,
                error=str(exc),
            )
