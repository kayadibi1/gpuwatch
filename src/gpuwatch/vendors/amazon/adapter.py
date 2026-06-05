"""Amazon adapter — Phase 5 detection only (first-party ONLY).

The condition verifier enforces `Sold by == Amazon.com` exactly. Warehouse
(`Amazon Warehouse`), Renewed (`Amazon Renewed`), and any third-party
seller name are rejected via _SOLD_BY_DENY_SUBSTRINGS + allowlist.
"""
from __future__ import annotations

import re
from pathlib import Path

import structlog

from gpuwatch.core.tokens import ConfirmedPurchaseToken
from gpuwatch.net.http import GpuwatchHttpClient
from gpuwatch.vendors._http_adapter import parse_product_page
from gpuwatch.vendors._selectors import Selectors, load_selectors
from gpuwatch.vendors.base import CheckoutResult, CheckResult, VendorAdapter

log = structlog.get_logger(__name__)
_SELECTORS_PATH = Path(__file__).resolve().parent / "selectors.yaml"


class AmazonAdapter(VendorAdapter):
    name = "amazon"

    def __init__(
        self,
        product_urls: list[str],
        http: GpuwatchHttpClient,
        selectors: Selectors | None = None,
    ) -> None:
        self._urls = list(product_urls)
        self._http = http
        self._selectors = selectors or load_selectors(_SELECTORS_PATH)

    async def check_stock(self) -> list[CheckResult]:
        out: list[CheckResult] = []
        for url in self._urls:
            try:
                resp = await self._http.get(url)
            except Exception as exc:  # noqa: BLE001
                log.warning("amazon.fetch_failed", url=url, error=str(exc))
                continue
            parsed = parse_product_page(
                html=resp.text, url=url, vendor=self.name,
                selectors=self._selectors, ships_from_default="Amazon.com",
            )
            if parsed is None:
                continue
            out.append(CheckResult(
                vendor_sku=_sku(url), url=url, title=parsed.title,
                brand=None, model=None, price_cents=parsed.price_cents,
                in_stock=parsed.in_stock, signals=parsed.signals.model_dump(),
            ))
        return out

    async def add_to_cart(self, url: str) -> None:
        # TODO: USER — Amazon cart flow selectors.
        raise NotImplementedError("Amazon cart flow: fill selectors here")

    async def proceed_to_review(self) -> dict[str, object]:
        # TODO: USER — Amazon order-review parsing.
        raise NotImplementedError("Amazon review parse: fill here")

    async def place_order(self, token: ConfirmedPurchaseToken) -> CheckoutResult:
        # TODO: USER — Amazon place-order click.
        raise NotImplementedError("Amazon place-order: fill here")

    async def watch_order(self, order_number: str) -> str:
        raise NotImplementedError("Phase 5 order_watcher integration")


def _sku(url: str) -> str:
    m = re.search(r"/dp/([A-Z0-9]{10})", url)
    return m.group(1) if m else url
