"""Prometheus metric definitions. Module-level singletons; import and use."""
from __future__ import annotations

from prometheus_client import Counter, Histogram

CHECKS_TOTAL = Counter(
    "gpuwatch_checks_total", "Total detection checks performed", ["vendor"],
)
CHECK_LATENCY = Histogram(
    "gpuwatch_check_latency_seconds",
    "Latency of a single vendor check in seconds",
    ["vendor"],
)
IN_STOCK_EVENTS = Counter(
    "gpuwatch_in_stock_events_total",
    "In-stock events detected (after double-check)", ["vendor"],
)
NEAR_MISSES = Counter(
    "gpuwatch_near_misses_total",
    "Listings that passed detection but were rejected downstream",
    ["vendor", "reason"],
)
PURCHASE_ATTEMPTS = Counter(
    "gpuwatch_purchase_attempts_total",
    "Purchase attempts by terminal state",
    ["vendor", "state"],
)
ERRORS_TOTAL = Counter(
    "gpuwatch_errors_total",
    "Errors by vendor and kind (fetch_failed, parse_failed, etc.)",
    ["vendor", "kind"],
)
