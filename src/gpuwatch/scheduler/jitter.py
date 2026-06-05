"""Jittered poll-interval generator.

Produces uniformly-random seconds in [min_s, max_s], enforcing a hard
floor (`absolute_min_s`) that cannot be crossed regardless of per-vendor
overrides. This is defense-in-depth against a misconfiguration that
would hammer a vendor faster than a reasonable human shopper.
"""
from __future__ import annotations

import random


def next_interval_seconds(
    *,
    min_s: int,
    max_s: int,
    absolute_min_s: int = 30,
) -> int:
    """Return a random integer in [min_s, max_s].

    Raises ValueError if:
      - min_s < absolute_min_s
      - max_s < min_s
    """
    if min_s < absolute_min_s:
        raise ValueError(
            f"min_s={min_s} below absolute_min_s={absolute_min_s}"
        )
    if max_s < min_s:
        raise ValueError(f"max_s={max_s} < min_s={min_s}")
    if max_s == min_s:
        return min_s
    return random.randint(min_s, max_s)  # nosec B311 - not security-sensitive
