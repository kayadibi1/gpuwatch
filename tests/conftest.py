"""Shared pytest fixtures."""
from __future__ import annotations

import pytest
import structlog


@pytest.fixture(autouse=True)
def _reset_structlog_cache() -> None:
    """Reset structlog's cached PrintLogger between tests.

    `configure_logging()` (called by `test_configure_logging_emits_json`)
    binds structlog's PrintLoggerFactory to `sys.stdout`. Pytest replaces
    `sys.stdout` per-test and closes the capture file on teardown. Without
    a reset, later tests that log through structlog (e.g. router error
    paths) hit "I/O operation on closed file". Resetting forces structlog
    to fall back to its default LazyLogger factory, which re-reads
    `sys.stdout` lazily.
    """
    structlog.reset_defaults()
