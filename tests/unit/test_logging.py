from __future__ import annotations

import json
import logging

from gpuwatch.core.logging import configure_logging, redact_processor


def test_redact_processor_masks_sensitive_keys() -> None:
    event = {
        "event": "auth",
        "telegram_bot_token": "123:abcdef",
        "password": "hunter2",
        "card_number": "4242424242424242",
        "cvv": "123",
        "user": "sidar",
    }
    out = redact_processor(None, "info", dict(event))
    assert out["telegram_bot_token"] == "***REDACTED***"
    assert out["password"] == "***REDACTED***"
    assert out["card_number"] == "***REDACTED***"
    assert out["cvv"] == "***REDACTED***"
    assert out["user"] == "sidar"


def test_redact_processor_is_case_insensitive() -> None:
    out = redact_processor(None, "info", {"event": "x", "API_TOKEN": "t", "MySecret": "s"})
    assert out["API_TOKEN"] == "***REDACTED***"
    assert out["MySecret"] == "***REDACTED***"


def test_configure_logging_emits_json(capsys, tmp_path) -> None:
    configure_logging(level="INFO", logs_dir=tmp_path)
    log = logging.getLogger("test")
    import structlog
    slog = structlog.get_logger("test")
    slog.info("hello", password="x", user="u")
    captured = capsys.readouterr()
    # The last line should be JSON with the redacted password
    lines = [line for line in captured.out.splitlines() if line.strip()]
    assert lines, "expected at least one log line on stdout"
    payload = json.loads(lines[-1])
    assert payload["event"] == "hello"
    assert payload["password"] == "***REDACTED***"
    assert payload["user"] == "u"
