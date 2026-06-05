"""Human-pace timing helpers.

Deliberately simple — no Bezier mouse curves, no stealth-adjacent tricks.
Just randomized pauses and a `scroll_before_click` helper so the browser
behaves like someone reading a page rather than robotically jumping to
buttons.
"""
from __future__ import annotations

import asyncio
import random


def random_delay_seconds(low: float, high: float) -> float:
    if low < 0 or high < low:
        raise ValueError(f"bad range: [{low}, {high}]")
    return random.uniform(low, high)  # nosec B311 - not security-sensitive


async def human_pause(low: float = 0.2, high: float = 0.8) -> None:
    await asyncio.sleep(random_delay_seconds(low, high))


async def scroll_and_pause(page, y_offset: int = 400) -> None:
    """Smooth-ish scroll then pause. Uses Playwright page; duck-typed here."""
    await page.evaluate(f"window.scrollBy(0, {y_offset})")
    await human_pause(0.3, 1.0)
