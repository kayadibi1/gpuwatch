"""curl_cffi-based HTTP client with Chrome TLS fingerprint impersonation.

Drop-in alternative to GpuwatchHttpClient for vendors whose anti-bot
protection fingerprints TLS (JA3) and rejects Python's default SSL
ClientHello. curl_cffi wraps curl-impersonate which provides real
Chrome/Firefox/Safari TLS fingerprints.

Same interface as GpuwatchHttpClient: `async get(url)` returning an
object with `.text` and `.status_code`, plus `aclose()`.
"""
from __future__ import annotations

import asyncio
import random
import time
from collections import defaultdict
from urllib.parse import urlparse

import structlog
from curl_cffi.requests import AsyncSession
from curl_cffi.requests.exceptions import RequestException

from gpuwatch.net.http import CircuitBreakerOpen

log = structlog.get_logger(__name__)


class GpuwatchCffiClient:
    def __init__(
        self,
        *,
        impersonate: str = "chrome120",
        timeout: float = 20.0,
        max_retries: int = 3,
        base_backoff: float = 0.5,
        max_backoff: float = 30.0,
        cb_threshold: int = 5,
        cb_reset_seconds: float = 60.0,
    ) -> None:
        self._session = AsyncSession()
        self._impersonate = impersonate
        self._timeout = timeout
        self._max_retries = max_retries
        self._base_backoff = base_backoff
        self._max_backoff = max_backoff
        self._cb_threshold = cb_threshold
        self._cb_reset_seconds = cb_reset_seconds
        self._failures: dict[str, int] = defaultdict(int)
        self._opened_at: dict[str, float] = {}

    async def aclose(self) -> None:
        await self._session.close()

    async def get(self, url: str, **_kwargs):  # noqa: ANN201
        host = urlparse(url).hostname or ""
        self._check_circuit(host)
        attempt = 0
        last_exc: Exception | None = None
        while True:
            attempt += 1
            try:
                resp = await self._session.get(
                    url, impersonate=self._impersonate, timeout=self._timeout,
                )
            except RequestException as exc:
                last_exc = exc
                self._record_failure(host)
                if attempt > self._max_retries:
                    log.warning("cffi.transport_error_final", host=host, error=str(exc))
                    raise
                await asyncio.sleep(self._backoff(attempt))
                continue

            if resp.status_code in (429, 503):
                retry_after = resp.headers.get("Retry-After")
                try:
                    delay = float(retry_after) if retry_after else self._backoff(attempt)
                except (TypeError, ValueError):
                    delay = self._backoff(attempt)
                if attempt > self._max_retries:
                    self._record_failure(host)
                    raise RuntimeError(f"{resp.status_code} from {host}")
                await asyncio.sleep(delay)
                continue

            if 500 <= resp.status_code < 600:
                self._record_failure(host)
                if attempt > self._max_retries:
                    raise RuntimeError(f"{resp.status_code} from {host}")
                await asyncio.sleep(self._backoff(attempt))
                continue

            if resp.status_code >= 400:
                # 403/404/etc: don't retry, just raise.
                self._record_failure(host)
                raise RuntimeError(f"{resp.status_code} from {host}: {url}")

            self._reset_failures(host)
            return _CffiResponse(resp)

    def _check_circuit(self, host: str) -> None:
        opened = self._opened_at.get(host)
        if opened is None:
            return
        if time.monotonic() - opened < self._cb_reset_seconds:
            raise CircuitBreakerOpen(f"circuit open for {host}")
        self._opened_at.pop(host, None)
        self._failures[host] = 0

    def _record_failure(self, host: str) -> None:
        self._failures[host] += 1
        if self._failures[host] >= self._cb_threshold:
            self._opened_at[host] = time.monotonic()
            log.warning("cffi.circuit_breaker_open", host=host)

    def _reset_failures(self, host: str) -> None:
        self._failures[host] = 0
        self._opened_at.pop(host, None)

    def _backoff(self, attempt: int) -> float:
        delay = min(self._base_backoff * (2 ** (attempt - 1)), self._max_backoff)
        return delay * (0.5 + random.random())  # nosec B311 - jitter, not security


class _CffiResponse:
    """Duck-typed response compatible with what parsers expect (.text, .status_code)."""

    def __init__(self, resp) -> None:  # noqa: ANN001
        self._resp = resp

    @property
    def text(self) -> str:
        return self._resp.text

    @property
    def status_code(self) -> int:
        return int(self._resp.status_code)

    @property
    def url(self) -> str:
        return str(self._resp.url)

    @property
    def headers(self):  # noqa: ANN201
        return self._resp.headers
