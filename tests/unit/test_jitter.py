from __future__ import annotations

import pytest

from gpuwatch.scheduler.jitter import next_interval_seconds


def test_interval_within_bounds() -> None:
    for _ in range(200):
        v = next_interval_seconds(min_s=45, max_s=180)
        assert 45 <= v <= 180


def test_floor_enforced_when_min_below_absolute() -> None:
    with pytest.raises(ValueError):
        next_interval_seconds(min_s=20, max_s=180, absolute_min_s=30)


def test_max_must_be_ge_min() -> None:
    with pytest.raises(ValueError):
        next_interval_seconds(min_s=120, max_s=60)


def test_equal_bounds_returns_constant() -> None:
    v = next_interval_seconds(min_s=60, max_s=60)
    assert v == 60


def test_distribution_roughly_uniform() -> None:
    """Sanity check: 1000 draws spread across the full range."""
    samples = [next_interval_seconds(min_s=45, max_s=180) for _ in range(1000)]
    lower_third = sum(1 for s in samples if s < 90)
    mid_third = sum(1 for s in samples if 90 <= s < 135)
    upper_third = sum(1 for s in samples if s >= 135)
    assert lower_third > 200
    assert mid_third > 200
    assert upper_third > 200
