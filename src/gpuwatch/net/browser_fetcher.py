"""Playwright-backed HTML fetcher.

For vendors whose static HTML is useless (SPAs) or whose servers block
non-browser TLS fingerprints beyond curl_cffi's reach. Same interface as
GpuwatchHttpClient / GpuwatchCffiClient -- `async get(url)` returns an
object with `.text` and `.status_code`.

Design:
 - One persistent Chromium context per vendor, rooted at
   sessions/<vendor>/. Reuses the logged-in session set up via
   scripts/vendor_login.py.
 - A single Page is kept alive across polls to avoid per-poll launch
   cost. If navigation fails, the page is reset and the next call opens
   a fresh one.
 - Lock ensures only one goto-and-read runs at a time for a given
   fetcher. Daemon polls a given vendor serially anyway.

Limitation: Chromium refuses to open two instances against the same
user_data_dir. Don't run `gpuwatch run` concurrently with
scripts/vendor_login.py for the same vendor.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from pathlib import Path

import structlog

log = structlog.get_logger(__name__)


@dataclass(frozen=True, slots=True)
class _BrowserResponse:
    text: str
    status_code: int
    url: str

    @property
    def headers(self) -> dict[str, str]:  # pragma: no cover - parity stub
        return {}


# Text / content markers that indicate an anti-bot challenge page, not
# the real product page. If any of these are present, the page isn't
# done resolving yet.
_CHALLENGE_MARKERS = (
    "Performing security verification",
    "Waiting for www.",
    "Just a moment",
    "Checking your browser",
    "Verify you are human",
    "cf-browser-verification",
    "dd={'rt'",               # DataDome JS challenge payload
    "geo.captcha-delivery.com",
)


def _looks_like_challenge(html: str) -> bool:
    if not html:
        return True
    if len(html) < 2_000:
        # Real product pages are tens to hundreds of KB; a sub-2KB
        # response is almost always a challenge, redirect stub, or error.
        return True
    return any(m in html for m in _CHALLENGE_MARKERS)


class GpuwatchBrowserFetcher:
    def __init__(
        self,
        *,
        vendor: str,
        sessions_root: Path,
        headless: bool = True,
        nav_timeout_ms: int = 60_000,
        wait_after_load_ms: int = 2_500,
    ) -> None:
        self._vendor = vendor
        self._sessions_root = sessions_root
        self._headless = headless
        self._nav_timeout_ms = nav_timeout_ms
        self._wait_after_load_ms = wait_after_load_ms
        self._pw = None  # type: ignore[var-annotated]
        self._context = None  # type: ignore[var-annotated]
        self._page = None  # type: ignore[var-annotated]
        self._lock = asyncio.Lock()
        self._closed = False

    async def _ensure_open(self) -> None:
        if self._page is not None and not self._page.is_closed():
            return
        if self._closed:
            raise RuntimeError(f"fetcher for {self._vendor} already closed")

        # Reuse an existing context if it's still alive — just open a
        # fresh page. Otherwise tear down any stragglers before starting
        # new ones, so we don't leak playwright drivers + Chromium procs
        # on repeated reset_page cycles.
        if self._context is not None:
            try:
                self._page = await self._context.new_page()
                log.info("browser_fetcher.new_page",
                         vendor=self._vendor, headless=self._headless)
                return
            except Exception as exc:  # noqa: BLE001
                log.info("browser_fetcher.context_dead",
                         vendor=self._vendor, error=str(exc)[:120])
                await self._teardown()

        await self._teardown()  # belt-and-suspenders: kill any orphan refs

        from playwright.async_api import async_playwright

        user_data_dir = self._sessions_root / self._vendor
        user_data_dir.mkdir(parents=True, exist_ok=True)

        self._pw = await async_playwright().start()
        self._context = await self._pw.chromium.launch_persistent_context(
            user_data_dir=str(user_data_dir),
            headless=self._headless,
            args=[
                "--disable-extensions",
                "--disable-features=ExtensionsToolbarMenu",
                "--disable-blink-features=AutomationControlled",
                "--disable-http2",
                "--no-default-browser-check",
                "--no-first-run",
            ],
            viewport={"width": 1440, "height": 900},
            accept_downloads=False,
        )
        self._page = await self._context.new_page()
        log.info("browser_fetcher.opened", vendor=self._vendor, headless=self._headless)

    async def get(self, url: str) -> _BrowserResponse:
        async with self._lock:
            await self._ensure_open()
            assert self._page is not None

            # Try domcontentloaded first (fast path). If that times out,
            # fall back to 'load' which is more permissive and ignores
            # long-running background requests that never settle.
            resp = None
            try:
                resp = await self._page.goto(
                    url, wait_until="domcontentloaded",
                    timeout=self._nav_timeout_ms,
                )
            except Exception as exc:  # noqa: BLE001
                log.info("browser_fetcher.goto_soft_fail",
                         vendor=self._vendor, url=url, error=str(exc)[:120])
                # Give the slow-JS sites (Shape Security, Cloudflare) one
                # more try with a longer budget and looser wait condition.
                try:
                    resp = await self._page.goto(
                        url, wait_until="load",
                        timeout=self._nav_timeout_ms * 2,
                    )
                except Exception as exc2:  # noqa: BLE001
                    log.warning("browser_fetcher.goto_failed",
                               vendor=self._vendor, url=url,
                               error=str(exc2)[:120])
                    await self._reset_page()
                    raise

            try:
                await self._page.wait_for_load_state(
                    "networkidle", timeout=self._nav_timeout_ms,
                )
            except Exception:  # noqa: BLE001
                pass  # best-effort; some pages never fully settle

            await self._page.wait_for_timeout(self._wait_after_load_ms)

            # Challenge-page detection: Cloudflare interstitial and
            # DataDome's JS proof-of-work both return non-product HTML on
            # first read. If we see their markers, poll every 3s up to
            # ~18s total for the challenge to clear.
            html = await self._page.content()
            for _ in range(6):
                if not _looks_like_challenge(html):
                    break
                await self._page.wait_for_timeout(3_000)
                try:
                    html = await self._page.content()
                except Exception:  # noqa: BLE001
                    break

            status = int(resp.status) if resp is not None else 200
            return _BrowserResponse(text=html, status_code=status, url=url)

    async def _reset_page(self) -> None:
        try:
            if self._page is not None and not self._page.is_closed():
                await self._page.close()
        except Exception:
            pass
        self._page = None

    async def _teardown(self) -> None:
        try:
            if self._page is not None and not self._page.is_closed():
                await self._page.close()
        except Exception:
            pass
        self._page = None
        try:
            if self._context is not None:
                await self._context.close()
        except Exception:
            pass
        self._context = None
        try:
            if self._pw is not None:
                await self._pw.stop()
        except Exception:
            pass
        self._pw = None

    async def aclose(self) -> None:
        self._closed = True
        await self._teardown()
