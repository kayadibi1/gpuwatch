"""Opt-in Prometheus HTTP server."""
from __future__ import annotations

import structlog
from prometheus_client import start_http_server

log = structlog.get_logger(__name__)


def start_metrics_server(port: int = 9090) -> None:
    start_http_server(port)
    log.info("metrics_server.started", port=port)
