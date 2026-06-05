"""Global checkout mutex — invariant 5.

At most one checkout in flight across all vendors. Prevents the
detection-race where two vendors simultaneously surface in-stock events
and both pass the guardrail check (seeing zero prior purchases).

Usage:

    async with checkout_lock.acquire(vendor="bestbuy", timeout=30) as holder:
        # do cart-add, verify, screenshot, confirm, place_order
        ...

Outside the context, `current_holder()` can be queried for observability.
"""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass


class CheckoutLockBusy(Exception):
    """Raised when acquire() times out because another vendor holds the lock."""


@dataclass(slots=True)
class LockHolder:
    vendor: str


class CheckoutLock:
    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._holder: str | None = None

    def current_holder(self) -> str | None:
        return self._holder

    @asynccontextmanager
    async def acquire(self, vendor: str, timeout: float):
        try:
            await asyncio.wait_for(self._lock.acquire(), timeout=timeout)
        except asyncio.TimeoutError as exc:
            raise CheckoutLockBusy(
                f"checkout lock held by {self._holder!r}; {vendor} waited {timeout}s"
            ) from exc
        self._holder = vendor
        try:
            yield LockHolder(vendor=vendor)
        finally:
            self._holder = None
            self._lock.release()
