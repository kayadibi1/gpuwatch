"""Settings loader: merges config.toml + environment variables via pydantic-settings.

Secrets are NOT loaded here — use `gpuwatch.secrets` for keyring-backed values.
"""
from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class GeneralSettings(BaseModel):
    timezone: str = "America/Los_Angeles"
    dry_run_default: bool = True


class ShipToSettings(BaseModel):
    # Accept a single name or a list of acceptable names. The pre-click
    # verifier passes if the review-page ship-to name matches any entry
    # (case-insensitive, trimmed). Used when a user has multiple vendor
    # accounts registered under different names but all shipping to the
    # same physical address.
    name: str | list[str]
    street_number: str
    zip: str

    @field_validator("name", mode="after")
    @classmethod
    def _names_not_empty(cls, v: str | list[str]) -> str | list[str]:
        if isinstance(v, str):
            if not v.strip():
                raise ValueError("name must be non-empty")
            return v
        if not v or not all(isinstance(n, str) and n.strip() for n in v):
            raise ValueError("name list must be non-empty and all entries non-empty strings")
        return v

    @property
    def names(self) -> tuple[str, ...]:
        """Normalized tuple of acceptable names, regardless of config form."""
        if isinstance(self.name, str):
            return (self.name,)
        return tuple(self.name)


CardBrand = Literal["visa", "mastercard", "amex", "discover"]


class PaymentSettings(BaseModel):
    card_last4: str = Field(min_length=4, max_length=4, pattern=r"^\d{4}$")
    card_exp_month: int = Field(ge=1, le=12)
    card_exp_year: int = Field(ge=2024, le=2100)
    card_brand: CardBrand

    @field_validator("card_brand", mode="before")
    @classmethod
    def lower(cls, v: str) -> str:
        if isinstance(v, str):
            v = v.lower()
        allowed = {"visa", "mastercard", "amex", "discover"}
        if v not in allowed:
            raise ValueError(f"card_brand must be one of {sorted(allowed)}")
        return v


class SchedulerSettings(BaseModel):
    min_poll_seconds: int = 45
    max_poll_seconds: int = 180
    absolute_min_seconds: int = 30

    @model_validator(mode="after")
    def _check_floor(self) -> "SchedulerSettings":
        if self.min_poll_seconds < self.absolute_min_seconds:
            raise ValueError(
                f"min_poll_seconds ({self.min_poll_seconds}) must be >= "
                f"absolute_min_seconds ({self.absolute_min_seconds})"
            )
        if self.max_poll_seconds < self.min_poll_seconds:
            raise ValueError("max_poll_seconds must be >= min_poll_seconds")
        return self


class NotificationSettings(BaseModel):
    primary: Literal["telegram", "email"] = "telegram"
    fallback: Literal["telegram", "email"] | None = "email"
    # If True, send Telegram pings when an in-stock 5090 is detected but
    # filtered out by the matcher (price over cap, wrong SKU, etc) OR by
    # the condition verifier (marketplace seller, open-box, refurb).
    # Default False because most near-misses are just "5090 at $3,600"
    # noise once you have enabled vendors actively polling. Set True if
    # you want confirmation the tool is seeing listings.
    near_miss_alerts: bool = False


class ObservabilitySettings(BaseModel):
    prometheus_enabled: bool = False
    prometheus_port: int = 9090
    daily_summary_hour: int = Field(ge=0, le=23, default=9)


class VendorSettings(BaseModel):
    enabled: bool = False
    full_auto_after_first: bool = False
    product_urls: list[str] = Field(default_factory=list)
    # Optional second URL list: open-box / outlet product pages for the
    # same vendor. Detection uses the same adapter + fetcher but with
    # relaxed condition rules (DamagedCondition accepted) and a lower
    # price cap (OPENBOX_CAP_CENTS). Intended for "good deal on an
    # open-box 5090" alerts, not autopurchase.
    openbox_urls: list[str] = Field(default_factory=list)
    # "http" uses the shared curl_cffi client (fast, but blocked by some
    # anti-bot stacks). "playwright" opens a headless Chromium reusing
    # the per-vendor persistent session, parses JS-rendered DOM (slower
    # but handles SPAs and TLS-fingerprint-blocked sites). "nodriver"
    # uses the undetected-chromedriver successor, which avoids CDP
    # fingerprinting and includes a built-in Cloudflare challenge
    # solver -- best option for CF/DataDome-protected vendors.
    fetcher: Literal["http", "playwright", "nodriver"] = "http"
    # When fetcher="nodriver": headless=True is easier on system resources
    # but fails Cloudflare's fingerprint check on some vendors. Set to
    # false to run visible Chrome windows (needed for CF-stubborn sites
    # like Micro Center, B&H). Window position is pushed off-screen to
    # reduce visual disruption.
    nodriver_headless: bool = True
    # Skip the 3-5s double-check re-poll after an in-stock match. Cuts
    # ~4-5s off alert latency for this vendor. Only safe for vendors
    # where false-positive "in stock" flashes are essentially never
    # observed (e.g., first-party Newegg listings). Defaults False
    # (keep the double-check) for all vendors -- opt in per vendor.
    skip_double_check: bool = False


class Settings(BaseSettings):
    """Top-level runtime settings. Config file path and path env vars come
    from BaseSettings; structured sections come from the TOML file."""

    model_config = SettingsConfigDict(
        env_prefix="GPUWATCH_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    env: Literal["development", "production"] = "development"
    log_level: str = "INFO"
    config_path: Path = Path("./config.toml")
    data_dir: Path = Path("./data")
    sessions_dir: Path = Path("./sessions")
    screenshots_dir: Path = Path("./screenshots")
    logs_dir: Path = Path("./logs")

    general: GeneralSettings = GeneralSettings()
    ship_to: ShipToSettings | None = None
    payment: PaymentSettings | None = None
    scheduler: SchedulerSettings = SchedulerSettings()
    notifications: NotificationSettings = NotificationSettings()
    observability: ObservabilitySettings = ObservabilitySettings()
    vendors: dict[str, VendorSettings] = Field(default_factory=dict)


def load_settings() -> Settings:
    """Load settings: env-vars for paths, TOML for structured sections.

    Raises ValueError on validation failure. Never silently uses defaults
    for safety-critical sections (ship_to, payment) — if the TOML is
    missing them, they remain None and downstream code must fail closed.
    """
    env_settings = Settings()
    if not env_settings.config_path.exists():
        return env_settings

    raw = tomllib.loads(env_settings.config_path.read_text(encoding="utf-8"))
    merged = env_settings.model_dump()
    for key in (
        "general", "ship_to", "payment", "scheduler",
        "notifications", "observability", "vendors",
    ):
        if key in raw:
            merged[key] = raw[key]
    return Settings.model_validate(merged)
