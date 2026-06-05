"""Costco adapter — Phase 5 detection only.

Costco.com is first-party only (no marketplace). Like Micro Center, we
don't enforce a Sold-By allowlist — any listing on costco.com is, by
definition, sold by Costco. The URL blocklist and condition verifier
still apply to reject open-box / refurbished sections.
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


class CostcoAdapter(VendorAdapter):
    name = "costco"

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
                log.warning("costco.fetch_failed", url=url, error=str(exc))
                continue
            parsed = parse_product_page(
                html=resp.text, url=url, vendor=self.name,
                selectors=self._selectors, ships_from_default="Costco",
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
        # TODO: USER — Costco cart flow selectors.
        raise NotImplementedError("Costco cart flow: fill selectors here")

    async def proceed_to_review(self) -> dict[str, object]:
        # TODO: USER — Costco order-review parsing.
        raise NotImplementedError("Costco review parse: fill here")

    async def place_order(self, token: ConfirmedPurchaseToken) -> CheckoutResult:
        # TODO: USER — Costco place-order click.
        raise NotImplementedError("Costco place-order: fill here")

    async def watch_order(self, order_number: str) -> str:
        raise NotImplementedError("Phase 5 order_watcher integration")


def _sku(url: str) -> str:
    m = re.search(r"\.product\.(\d+)\.html", url)
    return m.group(1) if m else url
