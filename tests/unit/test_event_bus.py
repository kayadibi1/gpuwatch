from __future__ import annotations

import asyncio

import pytest

from gpuwatch.core.events import (
    CandidateEvent,
    ConfirmationDecidedEvent,
    EventBus,
    InStockEvent,
)


async def test_subscribe_and_publish_single_handler() -> None:
    bus = EventBus()
    received: list[InStockEvent] = []

    async def handler(evt: InStockEvent) -> None:
        received.append(evt)

    bus.subscribe(InStockEvent, handler)
    evt = InStockEvent(vendor="bestbuy", listing_id=1, price_cents=199_999)
    await bus.publish(evt)
    await bus.drain()
    assert received == [evt]


async def test_multiple_handlers_all_run() -> None:
    bus = EventBus()
    calls: list[str] = []

    async def h1(_: InStockEvent) -> None:
        calls.append("1")

    async def h2(_: InStockEvent) -> None:
        calls.append("2")

    bus.subscribe(InStockEvent, h1)
    bus.subscribe(InStockEvent, h2)
    await bus.publish(InStockEvent(vendor="x", listing_id=1, price_cents=100))
    await bus.drain()
    assert set(calls) == {"1", "2"}


async def test_handlers_isolated_across_event_types() -> None:
    bus = EventBus()
    in_stock: list[int] = []
    candidates: list[int] = []

    async def hi(e: InStockEvent) -> None:
        in_stock.append(e.listing_id)

    async def hc(e: CandidateEvent) -> None:
        candidates.append(e.listing_id)

    bus.subscribe(InStockEvent, hi)
    bus.subscribe(CandidateEvent, hc)
    await bus.publish(InStockEvent(vendor="x", listing_id=1, price_cents=100))
    await bus.publish(CandidateEvent(vendor="y", listing_id=2, reason="matched"))
    await bus.drain()
    assert in_stock == [1]
    assert candidates == [2]


async def test_handler_exception_does_not_kill_bus() -> None:
    bus = EventBus()
    good_ran = asyncio.Event()

    async def bad(_: InStockEvent) -> None:
        raise RuntimeError("boom")

    async def good(_: InStockEvent) -> None:
        good_ran.set()

    bus.subscribe(InStockEvent, bad)
    bus.subscribe(InStockEvent, good)
    await bus.publish(InStockEvent(vendor="x", listing_id=1, price_cents=100))
    await bus.drain()
    assert good_ran.is_set()


async def test_confirmation_decided_event_payload() -> None:
    evt = ConfirmationDecidedEvent(
        attempt_id=42,
        decision="confirm",
        decided_by="telegram:button",
    )
    assert evt.decision == "confirm"
