"""nodriver-backed HTML fetcher.

nodriver is the successor to undetected-chromedriver, written by the same
author after concluding that patching WebDriver-based tools was a losing
arms race. It avoids Chrome DevTools Protocol (CDP) detection by using
only a minimal CDP command subset and never calling Runtime.enable,
which anti-bot systems like Shape/Akamai specifically watch for.

Same duck-typed interface as GpuwatchCffiClient / GpuwatchBrowserFetcher:
`async get(url)` returns an object with `.text` and `.status_code`, plus
`aclose()`.

Additional feature: invokes `tab.verify_cf()` which is nodriver's built-in
Cloudflare challenge resolver. Helps with Cloudflare-protected sites
where plain Playwright stalls on the interstitial.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from pathlib import Path

import structlog


def find_playwright_chromium() -> str | None:
    """Locate the highest-versioned Playwright-bundled Chromium binary.

    Playwright's Chromium is isolated from the user's installed Chrome, so
    using it avoids profile-lock conflicts when the user also has Chrome
    open for normal browsing.
    """
    base = Path.home() / "AppData" / "Local" / "ms-playwright"
    if not base.exists():
        return None
    candidates: list[Path] = []
    for p in base.glob("chromium-*/chrome-win64/chrome.exe"):
        candidates.append(p)
    for p in base.glob("chromium-*/chrome-win/chrome.exe"):
        candidates.append(p)
    if not candidates:
        return None
    candidates.sort(
        key=lambda p: int(p.parent.parent.name.rsplit("-", 1)[-1]),
        reverse=True,
    )
    return str(candidates[0])

log = structlog.get_logger(__name__)


@dataclass(frozen=True, slots=True)
class _NdResponse:
    text: str
    status_code: int
    url: str

    @property
    def headers(self) -> dict[str, str]:  # pragma: no cover
        return {}


_CHALLENGE_MARKERS = (
    "Performing security verification",
    "Waiting for www.",
    "Just a moment",
    "Checking your browser",
    "Verify you are human",
    "cf-browser-verification",
    "dd={'rt'",
    "geo.captcha-delivery.com",
)


def _looks_like_challenge(html: str) -> bool:
    if not html or len(html) < 2_000:
        return True
    return any(m in html for m in _CHALLENGE_MARKERS)


class GpuwatchNodriverFetcher:
    def __init__(
        self,
        *,
        vendor: str,
        sessions_root: Path,
        headless: bool = True,
        nav_timeout_s: float = 60.0,
        wait_after_load_s: float = 3.0,
        extra_browser_args: list[str] | None = None,
        browser_executable_path: str | None = None,
    ) -> None:
        self._vendor = vendor
        self._sessions_root = sessions_root
        self._headless = headless
        self._nav_timeout_s = nav_timeout_s
        self._wait_after_load_s = wait_after_load_s
        self._extra_args = list(extra_browser_args or [])
        self._browser_executable_path = browser_executable_path
        self._browser = None
        self._tab = None
        self._minimized = False
        self._lock = asyncio.Lock()
        self._closed = False

    async def _ensure_open(self) -> None:
        if self._browser is not None and not getattr(self._browser, "stopped", True):
            return
        if self._closed:
            raise RuntimeError(f"fetcher for {self._vendor} already closed")
        import nodriver as uc

        user_data_dir = self._sessions_root / self._vendor
        user_data_dir.mkdir(parents=True, exist_ok=True)

        browser_args = [
            "--disable-extensions",
            "--no-default-browser-check",
            "--no-first-run",
            "--window-size=1440,900",
            "--window-position=2000,2000",
            *self._extra_args,
        ]

        exe = self._browser_executable_path or find_playwright_chromium()
        kwargs = {
            "headless": self._headless,
            "user_data_dir": str(user_data_dir),
            "browser_args": browser_args,
            "lang": "en-US",
        }
        if exe:
            kwargs["browser_executable_path"] = exe

        try:
            self._browser = await uc.start(**kwargs)
        except Exception as exc:  # noqa: BLE001
            # uc.start() may have spawned a Chrome subprocess before
            # failing. Try to clean it up so we don't leak processes.
            log.warning("nodriver_fetcher.start_failed",
                       vendor=self._vendor, error=str(exc)[:160])
            self._browser = None
            raise

        log.info("nodriver_fetcher.opened",
                 vendor=self._vendor, headless=self._headless, exe=exe)

    async def get(self, url: str) -> _NdResponse:
        async with self._lock:
            await self._ensure_open()
            assert self._browser is not None

            # Reuse a single persistent tab across polls. browser.get() on
            # first call creates the tab; subsequent calls navigate the
            # existing tab via tab.get(). This keeps the window minimized
            # across polls (Chrome raises focus each new-tab, not each
            # navigation) so headful vendors don't flash the screen.
            try:
                if self._tab is None:
                    self._tab = await asyncio.wait_for(
                        self._browser.get(url),
                        timeout=self._nav_timeout_s,
                    )
                else:
                    await asyncio.wait_for(
                        self._tab.get(url),
                        timeout=self._nav_timeout_s,
                    )
                tab = self._tab
            except Exception as exc:  # noqa: BLE001
                log.warning("nodriver_fetcher.goto_failed",
                           vendor=self._vendor, url=url, error=str(exc)[:160])
                await self._reset()
                raise

            # Minimize once on the first poll. Re-navigating the same tab
            # doesn't restore the window on Windows, so we don't need to
            # minimize every call.
            if not self._headless and not self._minimized:
                try:
                    await tab.minimize()
                    self._minimized = True
                except Exception:  # noqa: BLE001
                    pass

            await tab.sleep(self._wait_after_load_s)

            # If it looks like a Cloudflare challenge, try the built-in
            # verify_cf() solver. This is nodriver's headline feature.
            try:
                html = await tab.get_content()
            except Exception:
                html = ""
            if _looks_like_challenge(html):
                try:
                    await tab.verify_cf()
                    await tab.sleep(3)
                    html = await tab.get_content()
                except Exception as exc:  # noqa: BLE001
                    log.info("nodriver_fetcher.verify_cf_failed",
                             vendor=self._vendor, error=str(exc)[:120])

            # Fallback poll — give challenge more time if it still looks stuck.
            for _ in range(4):
                if not _looks_like_challenge(html):
                    break
                await tab.sleep(3)
                try:
                    html = await tab.get_content()
                except Exception:
                    break

            return _NdResponse(text=html or "", status_code=200, url=url)

    async def _reset(self) -> None:
        try:
            if self._browser is not None:
                self._browser.stop()
        except Exception:
            pass
        self._browser = None
        self._tab = None
        self._minimized = False

    async def aclose(self) -> None:
        self._closed = True
        try:
            if self._browser is not None:
                self._browser.stop()
        except Exception:
            pass
        self._browser = None
        self._tab = None
        self._minimized = False
