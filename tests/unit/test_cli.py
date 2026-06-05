from __future__ import annotations

import pytest
from click.testing import CliRunner

from gpuwatch.cli import cli


def test_cli_runs_and_shows_help() -> None:
    runner = CliRunner()
    r = runner.invoke(cli, ["--help"])
    assert r.exit_code == 0
    assert "gpuwatch" in r.output.lower()


def test_run_defaults_to_dry_run() -> None:
    runner = CliRunner()
    r = runner.invoke(cli, ["run", "--help"])
    assert r.exit_code == 0
    # The --dry-run flag should be documented as default-on.
    assert "--no-dry-run" in r.output or "dry_run" in r.output.lower()


def test_must_pass_explicit_flag_to_go_live() -> None:
    """Attempting to disable dry-run requires both a CLI flag AND env var."""
    runner = CliRunner()
    r = runner.invoke(cli, ["run", "--no-dry-run"])
    assert r.exit_code != 0
    assert "i-understand-this-will-spend-real-money" in r.output.lower() \
        or "i understand" in r.output.lower()


def test_reset_hold_requires_confirm_flag() -> None:
    runner = CliRunner()
    r = runner.invoke(cli, ["reset-hold", "--attempt-id", "1"])
    assert r.exit_code != 0


def test_test_notify_available() -> None:
    runner = CliRunner()
    r = runner.invoke(cli, ["test-notify", "--help"])
    assert r.exit_code == 0


def test_simulate_instock_available() -> None:
    runner = CliRunner()
    r = runner.invoke(cli, ["simulate-instock", "--help"])
    assert r.exit_code == 0


def test_test_notify_sends_through_both_channels(monkeypatch) -> None:
    """--test-notify dispatches a canary through primary and fallback."""
    from click.testing import CliRunner
    from gpuwatch.cli import cli

    sent: dict[str, list[str]] = {"tg": [], "email": []}

    async def _fake_test_notify_impl() -> tuple[bool, bool]:
        sent["tg"].append("ok")
        sent["email"].append("ok")
        return True, True

    import gpuwatch.cli as cli_mod
    monkeypatch.setattr(cli_mod, "_test_notify_impl", _fake_test_notify_impl)
    runner = CliRunner()
    r = runner.invoke(cli, ["test-notify"])
    assert r.exit_code == 0, r.output
    assert "telegram" in r.output.lower()
    assert "email" in r.output.lower()
