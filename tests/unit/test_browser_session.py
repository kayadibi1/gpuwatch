from __future__ import annotations

from pathlib import Path

import pytest

from gpuwatch.browser.session import BrowserSessionConfig, build_launch_args


def test_config_isolates_user_data_dir_per_vendor(tmp_path: Path) -> None:
    cfg = BrowserSessionConfig(
        vendor="bestbuy", sessions_root=tmp_path, screenshots_dir=tmp_path / "s",
    )
    assert cfg.user_data_dir == tmp_path / "bestbuy"


def test_launch_args_include_safety_flags() -> None:
    cfg = BrowserSessionConfig(
        vendor="x", sessions_root=Path("/tmp/s"), screenshots_dir=Path("/tmp/ss"),
    )
    args = build_launch_args(cfg)
    assert "--disable-extensions" in args
    assert "--disable-features=ExtensionsToolbarMenu" in args


def test_vendor_required() -> None:
    with pytest.raises(ValueError):
        BrowserSessionConfig(
            vendor="", sessions_root=Path("/tmp"), screenshots_dir=Path("/tmp/ss"),
        )
