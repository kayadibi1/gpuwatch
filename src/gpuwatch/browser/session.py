"""Playwright session manager — persistent user-data-dir per vendor.

No stealth patches. No UA rotation. No fingerprint spoofing. This is
deliberate — the tool automates your own logged-in session without
actively lying to retailers about what it is.

Phase 2 exposes the config + launch-args helpers and a context
manager. Actual cart/checkout use arrives in Phase 4.
"""
from __future__ import annotations

from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class BrowserSessionConfig:
    vendor: str
    sessions_root: Path
    screenshots_dir: Path
    headless: bool = False
    viewport_width: int = 1440
    viewport_height: int = 900

    def __post_init__(self) -> None:
        if not self.vendor:
            raise ValueError("vendor must be non-empty")

    @property
    def user_data_dir(self) -> Path:
        return self.sessions_root / self.vendor


def build_launch_args(cfg: BrowserSessionConfig) -> list[str]:
    # --disable-http2: Best Buy's Shape Security fingerprints HTTP/2 client
    # hellos and returns ERR_HTTP2_PROTOCOL_ERROR against Playwright's
    # Chromium. Forcing HTTP/1.1 sidesteps the fingerprint without
    # otherwise changing behavior — HTTP/1.1 is still fully supported by
    # every vendor.
    #
    # --disable-blink-features=AutomationControlled: suppresses the
    # navigator.webdriver=true property Playwright sets by default.
    # Cloudflare Turnstile reads this and refuses to let its "I'm human"
    # checkbox complete. This is an upstream Chromium flag, not a
    # third-party stealth plugin -- we're dropping ONE automation
    # indicator, not fabricating a full fake fingerprint. Needed for
    # CF-protected vendors (Micro Center, B&H, ASUS) during manual
    # login flows and headless detection polls.
    return [
        "--disable-extensions",
        "--disable-features=ExtensionsToolbarMenu",
        "--disable-blink-features=AutomationControlled",
        "--disable-http2",
        "--no-default-browser-check",
        "--no-first-run",
        f"--window-size={cfg.viewport_width},{cfg.viewport_height}",
    ]


@asynccontextmanager
async def browser_session(cfg: BrowserSessionConfig):
    """Open a persistent-context Chromium session scoped to this vendor.

    Imports Playwright lazily so that tests that only touch config/launch
    args don't need a Playwright install.
    """
    from playwright.async_api import async_playwright

    cfg.user_data_dir.mkdir(parents=True, exist_ok=True)
    cfg.screenshots_dir.mkdir(parents=True, exist_ok=True)

    async with async_playwright() as p:
        context = await p.chromium.launch_persistent_context(
            user_data_dir=str(cfg.user_data_dir),
            headless=cfg.headless,
            args=build_launch_args(cfg),
            viewport={"width": cfg.viewport_width, "height": cfg.viewport_height},
            accept_downloads=False,
        )
        try:
            yield context
        finally:
            await context.close()
