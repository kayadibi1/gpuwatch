"""Enable/disable toggle round-trips through config_io without data loss."""
from __future__ import annotations

from pathlib import Path

from gpuwatch.web import config_io


def _seed(path: Path) -> None:
    path.write_text(
        "\n".join([
            "[general]",
            'timezone = "America/New_York"',
            "dry_run_default = true",
            "",
            "[ship_to]",
            'name = "Test User"',
            'street_number = "123"',
            'zip = "12345"',
            "",
            "[payment]",
            'card_last4 = "4242"',
            "card_exp_month = 12",
            "card_exp_year = 2030",
            'card_brand = "visa"',
            "",
            "[scheduler]",
            "min_poll_seconds = 45",
            "max_poll_seconds = 180",
            "absolute_min_seconds = 30",
            "",
            "[vendors.newegg]",
            "enabled = false",
            'fetcher = "http"',
            "product_urls = [",
            '  "https://www.newegg.com/p/A",',
            '  "https://www.newegg.com/p/B",',
            "]",
            "openbox_urls = [",
            '  "https://www.newegg.com/openbox/A",',
            "]",
            "",
        ]),
        encoding="utf-8",
    )


def test_toggle_flips_enabled_and_preserves_urls(tmp_path: Path) -> None:
    cfg_path = tmp_path / "config.toml"
    _seed(cfg_path)

    cfg = config_io.load(cfg_path)
    assert cfg["vendors"]["newegg"]["enabled"] is False
    assert cfg["vendors"]["newegg"]["product_urls"] == [
        "https://www.newegg.com/p/A",
        "https://www.newegg.com/p/B",
    ]

    # Toggle on
    cfg["vendors"]["newegg"]["enabled"] = not cfg["vendors"]["newegg"]["enabled"]
    config_io.save(cfg_path, cfg)

    reloaded = config_io.load(cfg_path)
    assert reloaded["vendors"]["newegg"]["enabled"] is True
    assert reloaded["vendors"]["newegg"]["product_urls"] == [
        "https://www.newegg.com/p/A",
        "https://www.newegg.com/p/B",
    ]
    assert reloaded["vendors"]["newegg"]["openbox_urls"] == [
        "https://www.newegg.com/openbox/A",
    ]

    # Toggle off again
    reloaded["vendors"]["newegg"]["enabled"] = False
    config_io.save(cfg_path, reloaded)
    again = config_io.load(cfg_path)
    assert again["vendors"]["newegg"]["enabled"] is False
    # URLs still intact after two round-trips.
    assert again["vendors"]["newegg"]["product_urls"] == [
        "https://www.newegg.com/p/A",
        "https://www.newegg.com/p/B",
    ]


def test_toggle_creates_vendor_section_if_missing(tmp_path: Path) -> None:
    """Toggling a vendor that doesn't exist yet in config should just work."""
    cfg_path = tmp_path / "config.toml"
    _seed(cfg_path)

    cfg = config_io.load(cfg_path)
    cfg.setdefault("vendors", {}).setdefault("brandnew", {})["enabled"] = True
    config_io.save(cfg_path, cfg)

    reloaded = config_io.load(cfg_path)
    assert reloaded["vendors"]["brandnew"]["enabled"] is True
