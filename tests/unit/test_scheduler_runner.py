from __future__ import annotations

import asyncio

import pytest

from gpuwatch.scheduler.runner import DetectionRunner


async def test_registers_one_job_per_vendor() -> None:
    calls: list[str] = []

    async def vendor_a() -> None:
        calls.append("a")

    async def vendor_b() -> None:
        calls.append("b")

    runner = DetectionRunner(min_s=30, max_s=30, absolute_min_s=30)
    runner.add_vendor_job("a", vendor_a)
    runner.add_vendor_job("b", vendor_b)
    assert set(runner.registered_vendors()) == {"a", "b"}


async def test_start_triggers_jobs_once_when_run_now_called() -> None:
    calls: list[str] = []

    async def vendor_x() -> None:
        calls.append("x")

    runner = DetectionRunner(min_s=30, max_s=30, absolute_min_s=30)
    runner.add_vendor_job("x", vendor_x)
    await runner.start()
    await runner.run_once_now("x")
    await asyncio.sleep(0.05)
    await runner.shutdown()
    assert "x" in calls


async def test_pause_and_resume() -> None:
    runner = DetectionRunner(min_s=30, max_s=30)
    called: list[str] = []

    async def j() -> None:
        called.append("x")

    runner.add_vendor_job("x", j)
    await runner.start()
    runner.pause_all()
    assert runner.is_paused()
    runner.resume_all()
    assert not runner.is_paused()
    await runner.shutdown()


async def test_duplicate_vendor_rejected() -> None:
    runner = DetectionRunner(min_s=30, max_s=30)

    async def j() -> None:
        return None

    runner.add_vendor_job("x", j)
    with pytest.raises(ValueError):
        runner.add_vendor_job("x", j)
