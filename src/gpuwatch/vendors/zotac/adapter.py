"""ZOTAC storefront adapter — Phase 5 detection stub."""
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


class ZotacAdapter(VendorAdapter):
    name = "zotac"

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
                log.warning("zotac.fetch_failed", url=url, error=str(exc))
                continue
            parsed = parse_product_page(
                html=resp.text, url=url, vendor=self.name,
                selectors=self._selectors, ships_from_default="ZOTAC",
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
        # TODO: USER — ZOTAC cart flow selectors.
        raise NotImplementedError("ZOTAC cart flow: fill selectors here")

    async def proceed_to_review(self) -> dict[str, object]:
        # TODO: USER — ZOTAC order-review parsing.
        raise NotImplementedError("ZOTAC review parse: fill here")

    async def place_order(self, token: ConfirmedPurchaseToken) -> CheckoutResult:
        # TODO: USER — ZOTAC place-order click.
        raise NotImplementedError("ZOTAC place-order: fill here")

    async def watch_order(self, order_number: str) -> str:
        raise NotImplementedError("Phase 5 order_watcher integration")


def _sku(url: str) -> str:
    m = re.search(r"/us/product/([a-z0-9-]+)", url)
    return m.group(1) if m else url
