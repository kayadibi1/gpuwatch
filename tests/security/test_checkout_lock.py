from __future__ import annotations

import asyncio

import pytest

from gpuwatch.core.checkout_lock import CheckoutLock, CheckoutLockBusy

pytestmark = pytest.mark.security


async def test_only_one_holder_at_a_time() -> None:
    lock = CheckoutLock()
    results: list[str] = []

    async def worker(name: str) -> None:
        async with lock.acquire(vendor=name, timeout=5) as holder:
            results.append(f"{name}:enter:{holder.vendor}")
            await asyncio.sleep(0.05)
            results.append(f"{name}:exit")

    await asyncio.gather(worker("a"), worker("b"), worker("c"))
    # Each worker's enter/exit must be contiguous — no interleaving.
    enters = [r for r in results if ":enter:" in r]
    assert len(enters) == 3
    for i, enter in enumerate(enters):
        name = enter.split(":")[0]
        assert results[results.index(enter) + 1] == f"{name}:exit"


async def test_timeout_raises_busy() -> None:
    lock = CheckoutLock()

    async def holder() -> None:
        async with lock.acquire(vendor="a", timeout=5):
            await asyncio.sleep(0.5)

    async def contender() -> None:
        await asyncio.sleep(0.05)
        with pytest.raises(CheckoutLockBusy):
            async with lock.acquire(vendor="b", timeout=0.1):
                pass

    await asyncio.gather(holder(), contender())


async def test_current_holder_reports_vendor() -> None:
    lock = CheckoutLock()
    assert lock.current_holder() is None
    async with lock.acquire(vendor="xyz", timeout=1):
        assert lock.current_holder() == "xyz"
    assert lock.current_holder() is None
