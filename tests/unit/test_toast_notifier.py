"""WindowsToastNotifier degrades gracefully when plyer isn't usable."""
from __future__ import annotations

import sys
import types

import pytest

from gpuwatch.notify.toast import WindowsToastNotifier


async def test_send_no_op_when_plyer_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    """If plyer can't be imported, send() should log and return without raising."""
    # Ensure any cached plyer is gone and block the import.
    monkeypatch.delitem(sys.modules, "plyer", raising=False)
    real_import = __import__

    def _blocked_import(name, *args, **kwargs):
        if name == "plyer" or name.startswith("plyer."):
            raise ImportError("blocked for test")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr("builtins.__import__", _blocked_import)

    n = WindowsToastNotifier()
    # Must not raise — best-effort.
    await n.send(subject="hello", body="world")


async def test_send_invokes_plyer_notify(monkeypatch: pytest.MonkeyPatch) -> None:
    """With a mock plyer, send() passes the expected fields."""
    captured: dict = {}

    def fake_notify(**kwargs):
        captured.update(kwargs)

    fake_notification = types.SimpleNamespace(notify=fake_notify)
    fake_plyer = types.ModuleType("plyer")
    fake_plyer.notification = fake_notification  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "plyer", fake_plyer)

    n = WindowsToastNotifier(app_name="gw-test", timeout=7)
    await n.send(subject="hi", body="x" * 400)

    assert captured["title"] == "hi"
    # body is truncated to 256 chars
    assert len(captured["message"]) == 256
    assert captured["app_name"] == "gw-test"
    assert captured["timeout"] == 7


async def test_send_swallows_plyer_runtime_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """If plyer.notify() raises (e.g. no backend), send() should not propagate."""
    def boom(**kwargs):
        raise RuntimeError("no notification backend on this platform")

    fake_plyer = types.ModuleType("plyer")
    fake_plyer.notification = types.SimpleNamespace(notify=boom)  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "plyer", fake_plyer)

    n = WindowsToastNotifier()
    # Must not raise.
    await n.send(subject="s", body="b")
