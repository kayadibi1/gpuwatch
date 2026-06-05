"""Newegg adapter — Phase 2 detection only."""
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


class NeweggAdapter(VendorAdapter):
    name = "newegg"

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
                log.warning("newegg.fetch_failed", url=url, error=str(exc))
                continue
            parsed = parse_product_page(
                html=resp.text, url=url, vendor=self.name,
                selectors=self._selectors, ships_from_default="Newegg",
            )
            if parsed is None:
                continue
            out.append(CheckResult(
                vendor_sku=_sku(url),
                url=url, title=parsed.title, brand=None, model=None,
                price_cents=parsed.price_cents, in_stock=parsed.in_stock,
                signals=parsed.signals.model_dump(),
            ))
        return out

    def with_browser(self, context) -> "NeweggAdapter":
        """Phase 4: attach a Playwright persistent context."""
        self._context = context
        return self

    def page(self):  # noqa: ANN201 - Playwright Page, duck-typed
        if getattr(self, "_page", None) is None:
            raise RuntimeError(
                f"{self.name}: no browser page attached. "
                "Call with_browser(context) and navigate first."
            )
        return self._page

    async def add_to_cart(self, url: str) -> None:
        # TODO: USER — after manual login, fill in Newegg-specific selectors
        # for the Add-to-Cart button and the cart/checkout flow.
        raise NotImplementedError(
            "Newegg cart flow: fill selectors in vendors/newegg/adapter.py"
        )

    async def proceed_to_review(self) -> dict[str, object]:
        # TODO: USER — navigate to checkout and parse the order-review page.
        # Required output fields: see core.pre_click_verifier.ReviewPageData.
        raise NotImplementedError(
            "Newegg review parse: fill in vendors/newegg/adapter.py"
        )

    async def place_order(self, token: ConfirmedPurchaseToken) -> CheckoutResult:
        # TODO: USER — click Newegg's place-order button.
        # Return CheckoutResult(success=True, order_number=...) on success.
        raise NotImplementedError(
            "Newegg place-order: fill in vendors/newegg/adapter.py"
        )

    async def watch_order(self, order_number: str) -> str:
        raise NotImplementedError("Phase 5: order watcher")


def _sku(url: str) -> str:
    # Newegg: https://www.newegg.com/.../p/N82E16814126601
    m = re.search(r"/p/(N82E\d+)", url)
    return m.group(1) if m else url
