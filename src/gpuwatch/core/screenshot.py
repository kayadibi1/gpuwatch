"""Order-review screenshot capture.

Spec: screenshot must succeed before any click-to-place-order. Failure
of any kind (IOError, empty file, malformed PNG) aborts the checkout.
"""
from __future__ import annotations

from pathlib import Path
from typing import Protocol

import structlog

log = structlog.get_logger(__name__)

_PNG_MAGIC = b"\x89PNG\x0d\x0a\x1a\x0a"


class ScreenshotFailure(Exception):
    """Raised when screenshot capture fails or the output is invalid."""


class _PageLike(Protocol):
    async def screenshot(self, *, path: str, full_page: bool) -> bytes: ...


async def capture_with_precondition(
    page: _PageLike,
    out: Path,
    *,
    vendor: str,
    attempt_id: int,
) -> Path:
    """Capture a full-page screenshot or raise ScreenshotFailure.

    Verifies:
      - No exception from the browser
      - File exists and is non-empty
      - Starts with the PNG magic bytes
    """
    out.parent.mkdir(parents=True, exist_ok=True)
    try:
        await page.screenshot(path=str(out), full_page=True)
    except Exception as exc:  # noqa: BLE001
        log.warning(
            "screenshot.capture_error",
            vendor=vendor, attempt_id=attempt_id, error=str(exc),
        )
        raise ScreenshotFailure(f"capture failed: {exc}") from exc

    if not out.exists() or out.stat().st_size == 0:
        raise ScreenshotFailure(f"screenshot missing or empty: {out}")
    with out.open("rb") as fh:
        head = fh.read(len(_PNG_MAGIC))
    if head != _PNG_MAGIC:
        raise ScreenshotFailure(f"screenshot is not a valid PNG: {out}")
    return out
