from __future__ import annotations

from pathlib import Path

import pytest

from gpuwatch.core.screenshot import (
    ScreenshotFailure,
    capture_with_precondition,
)


class _OkPage:
    async def screenshot(self, *, path: str, full_page: bool) -> bytes:
        Path(path).write_bytes(b"\x89PNG\x0d\x0a\x1a\x0a" + b"x" * 100)
        return b"\x89PNG..."


class _FailingPage:
    async def screenshot(self, *, path: str, full_page: bool) -> bytes:
        raise RuntimeError("disk full")


async def test_successful_capture_writes_file(tmp_path: Path) -> None:
    page = _OkPage()
    path = await capture_with_precondition(
        page, tmp_path / "sub" / "x.png", vendor="bestbuy", attempt_id=42,
    )
    assert path.exists()
    assert path.stat().st_size > 8  # PNG signature + some bytes


async def test_empty_file_treated_as_failure(tmp_path: Path) -> None:
    class _EmptyPage:
        async def screenshot(self, *, path: str, full_page: bool) -> bytes:
            Path(path).write_bytes(b"")
            return b""

    with pytest.raises(ScreenshotFailure):
        await capture_with_precondition(
            _EmptyPage(), tmp_path / "x.png",
            vendor="bestbuy", attempt_id=42,
        )


async def test_exception_surfaces_as_screenshot_failure(tmp_path: Path) -> None:
    with pytest.raises(ScreenshotFailure):
        await capture_with_precondition(
            _FailingPage(), tmp_path / "x.png",
            vendor="bestbuy", attempt_id=42,
        )


async def test_invalid_png_magic_rejected(tmp_path: Path) -> None:
    class _TextPage:
        async def screenshot(self, *, path: str, full_page: bool) -> bytes:
            Path(path).write_bytes(b"not a png")
            return b""

    with pytest.raises(ScreenshotFailure):
        await capture_with_precondition(
            _TextPage(), tmp_path / "x.png",
            vendor="bestbuy", attempt_id=42,
        )
