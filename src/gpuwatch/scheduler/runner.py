"""APScheduler-based detection runner.

One async job per vendor, interval jittered each fire within
[min_s, max_s] (enforcing absolute_min_s floor).

Pause/resume covers the post-purchase "go quiet" flow: after a
SUCCEEDED order, pause_all() is called; the order_watcher decides
when to resume_all() on cancellation.
"""
from __future__ import annotations

from collections.abc import Awaitable, Callable

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger

from gpuwatch.scheduler.jitter import next_interval_seconds

JobFn = Callable[[], Awaitable[None]]


class DetectionRunner:
    def __init__(
        self,
        *,
        min_s: int,
        max_s: int,
        absolute_min_s: int = 30,
    ) -> None:
        self._sched = AsyncIOScheduler()
        self._min_s = min_s
        self._max_s = max_s
        self._abs_min = absolute_min_s
        self._jobs: dict[str, JobFn] = {}
        self._paused = False
        # Validate jitter bounds early.
        next_interval_seconds(min_s=min_s, max_s=max_s, absolute_min_s=absolute_min_s)

    def add_vendor_job(self, vendor: str, job_fn: JobFn) -> None:
        if vendor in self._jobs:
            raise ValueError(f"vendor {vendor!r} already registered")
        self._jobs[vendor] = job_fn
        self._schedule(vendor)

    def _schedule(self, vendor: str) -> None:
        seconds = next_interval_seconds(
            min_s=self._min_s, max_s=self._max_s, absolute_min_s=self._abs_min,
        )

        async def _wrapped() -> None:
            await self._jobs[vendor]()
            # Re-schedule with fresh jitter.
            self._sched.reschedule_job(
                job_id=vendor,
                trigger=IntervalTrigger(
                    seconds=next_interval_seconds(
                        min_s=self._min_s, max_s=self._max_s,
                        absolute_min_s=self._abs_min,
                    )
                ),
            )

        self._sched.add_job(
            _wrapped, trigger=IntervalTrigger(seconds=seconds), id=vendor,
        )

    def registered_vendors(self) -> list[str]:
        return sorted(self._jobs.keys())

    async def start(self) -> None:
        self._sched.start()

    async def shutdown(self) -> None:
        self._sched.shutdown(wait=False)

    def pause_all(self) -> None:
        for job_id in list(self._jobs.keys()):
            self._sched.pause_job(job_id)
        self._paused = True

    def resume_all(self) -> None:
        for job_id in list(self._jobs.keys()):
            self._sched.resume_job(job_id)
        self._paused = False

    def is_paused(self) -> bool:
        return self._paused

    async def run_once_now(self, vendor: str) -> None:
        """Test helper — invoke the vendor's job function directly."""
        await self._jobs[vendor]()
