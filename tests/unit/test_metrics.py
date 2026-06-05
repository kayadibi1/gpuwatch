from __future__ import annotations

from gpuwatch.observability.metrics import (
    CHECK_LATENCY,
    CHECKS_TOTAL,
    ERRORS_TOTAL,
    IN_STOCK_EVENTS,
    NEAR_MISSES,
    PURCHASE_ATTEMPTS,
)


def test_counters_increment() -> None:
    before = CHECKS_TOTAL.labels(vendor="bestbuy")._value.get()
    CHECKS_TOTAL.labels(vendor="bestbuy").inc()
    after = CHECKS_TOTAL.labels(vendor="bestbuy")._value.get()
    assert after == before + 1


def test_histogram_observe() -> None:
    CHECK_LATENCY.labels(vendor="bestbuy").observe(0.5)
    # Just confirm no exception.


def test_label_set_completeness() -> None:
    # Every labelled counter has the expected label names.
    assert set(CHECKS_TOTAL._labelnames) == {"vendor"}
    assert set(IN_STOCK_EVENTS._labelnames) == {"vendor"}
    assert set(NEAR_MISSES._labelnames) == {"vendor", "reason"}
    assert set(PURCHASE_ATTEMPTS._labelnames) == {"vendor", "state"}
    assert set(ERRORS_TOTAL._labelnames) == {"vendor", "kind"}
