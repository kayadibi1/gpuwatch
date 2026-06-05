"""Structured logging with a mandatory redaction processor.

Every log event — at every level — passes through `redact_processor` before
serialization. The processor masks any field whose name matches a sensitive
pattern. This is the single choke point for log hygiene; no module should
ever call `print()` or bypass structlog.
"""
from __future__ import annotations

import logging
import logging.handlers
import re
import sys
from pathlib import Path
from typing import Any

import structlog
from structlog.types import EventDict, WrappedLogger

_SENSITIVE_PATTERN = re.compile(
    r"(?i)(token|password|passwd|secret|pan|ccv|cvv|cvc|"
    r"card_number|card_num|api_key|bot_token|passphrase|"
    r"signing_key|auth|cookie|session_id)"
)
_REDACTED = "***REDACTED***"


def redact_processor(
    _logger: WrappedLogger | None,
    _method_name: str,
    event_dict: EventDict,
) -> EventDict:
    """Replace values of sensitive-looking keys with ***REDACTED***.

    Does not recurse into nested dicts — callers should not pass sensitive
    data inside nested structures. If they do, the nested key name is not
    inspected.
    """
    for key in list(event_dict.keys()):
        if _SENSITIVE_PATTERN.search(key):
            event_dict[key] = _REDACTED
    return event_dict


def configure_logging(level: str = "INFO", logs_dir: Path | None = None) -> None:
    """Configure structlog and stdlib logging.

    Logs go to stdout (JSON) and optionally to a rotating file in `logs_dir`.
    Must be called exactly once at process start.
    """
    timestamper = structlog.processors.TimeStamper(fmt="iso", utc=True)
    shared_processors: list[Any] = [
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        timestamper,
        redact_processor,
    ]

    structlog.configure(
        processors=[
            *shared_processors,
            structlog.processors.StackInfoRenderer(),
            structlog.dev.set_exc_info,
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(
            logging.getLevelName(level.upper())
        ),
        logger_factory=structlog.PrintLoggerFactory(file=sys.stdout),
        cache_logger_on_first_use=True,
    )

    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stdout)]
    if logs_dir is not None:
        logs_dir.mkdir(parents=True, exist_ok=True)
        file_handler = logging.handlers.TimedRotatingFileHandler(
            logs_dir / "gpuwatch.log",
            when="midnight",
            backupCount=30,
            encoding="utf-8",
        )
        handlers.append(file_handler)

    logging.basicConfig(
        level=level.upper(),
        format="%(message)s",
        handlers=handlers,
        force=True,
    )
