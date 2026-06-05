from __future__ import annotations

import time

from gpuwatch.browser.human import random_delay_seconds, human_pause


def test_random_delay_within_bounds() -> None:
    for _ in range(200):
        d = random_delay_seconds(0.3, 1.2)
        assert 0.3 <= d <= 1.2


async def test_human_pause_sleeps() -> None:
    start = time.monotonic()
    await human_pause(0.1, 0.15)
    elapsed = time.monotonic() - start
    assert elapsed >= 0.09
