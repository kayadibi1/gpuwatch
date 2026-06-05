from pathlib import Path

import pytest

from gpuwatch.settings import Settings, load_settings


def test_load_settings_reads_config_toml(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = tmp_path / "config.toml"
    cfg.write_text(
        '[general]\n'
        'timezone = "UTC"\n'
        'dry_run_default = true\n'
        '[ship_to]\n'
        'name = "Alice"\n'
        'street_number = "123"\n'
        'zip = "94107"\n'
        '[payment]\n'
        'card_last4 = "4242"\n'
        'card_exp_month = 12\n'
        'card_exp_year = 2030\n'
        'card_brand = "visa"\n'
        '[scheduler]\n'
        'min_poll_seconds = 45\n'
        'max_poll_seconds = 180\n'
        'absolute_min_seconds = 30\n'
        '[notifications]\n'
        'primary = "telegram"\n'
        'fallback = "email"\n'
        '[observability]\n'
        'prometheus_enabled = false\n'
        'prometheus_port = 9090\n'
        'daily_summary_hour = 9\n'
    )
    monkeypatch.setenv("GPUWATCH_CONFIG_PATH", str(cfg))
    monkeypatch.setenv("GPUWATCH_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("GPUWATCH_SESSIONS_DIR", str(tmp_path / "sessions"))
    monkeypatch.setenv("GPUWATCH_SCREENSHOTS_DIR", str(tmp_path / "screenshots"))
    monkeypatch.setenv("GPUWATCH_LOGS_DIR", str(tmp_path / "logs"))

    s = load_settings()

    assert s.general.dry_run_default is True
    assert s.ship_to.name == "Alice"
    assert s.payment.card_last4 == "4242"
    assert s.scheduler.min_poll_seconds == 45


def test_scheduler_rejects_interval_below_absolute_min() -> None:
    from gpuwatch.settings import SchedulerSettings
    with pytest.raises(ValueError):
        SchedulerSettings(min_poll_seconds=20, max_poll_seconds=180, absolute_min_seconds=30)


def test_card_brand_lowercased_and_validated() -> None:
    from gpuwatch.settings import PaymentSettings
    p = PaymentSettings(card_last4="4242", card_exp_month=12, card_exp_year=2030, card_brand="VISA")
    assert p.card_brand == "visa"
    with pytest.raises(ValueError):
        PaymentSettings(card_last4="4242", card_exp_month=12, card_exp_year=2030, card_brand="jcb")
