"""Best Buy vendor adapter — Phase 2 read-only (detection) portion.

check_stock() fetches the configured product URL(s) via the shared
httpx client, parses via parse_product_page(), runs the condition
verifier, and returns matching CheckResults.

Cart / checkout methods are stubbed and raise NotImplementedError —
they will be implemented in Phase 4 with Playwright.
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

_MODULE_DIR = Path(__file__).resolve().parent
_SELECTORS_PATH = _MODULE_DIR / "selectors.yaml"


class BestBuyAdapter(VendorAdapter):
    name = "bestbuy"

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
        results: list[CheckResult] = []
        for url in self._urls:
            try:
                resp = await self._http.get(url)
            except Exception as exc:  # noqa: BLE001
                log.warning("bestbuy.fetch_failed", url=url, error=str(exc))
                continue
            parsed = parse_product_page(
                html=resp.text,
                url=url,
                vendor=self.name,
                selectors=self._selectors,
                ships_from_default="Best Buy",
            )
            if parsed is None:
                log.warning("bestbuy.parse_failed", url=url)
                continue
            results.append(
                CheckResult(
                    vendor_sku=_extract_sku_from_url(url),
                    url=url,
                    title=parsed.title,
                    brand=None,
                    model=None,
                    price_cents=parsed.price_cents,
                    in_stock=parsed.in_stock,
                    signals=parsed.signals.model_dump(),
                )
            )
        return results

    def with_browser(self, context) -> "BestBuyAdapter":
        """Phase 4: attach a Playwright persistent context. Must be called
        before add_to_cart/proceed_to_review/place_order."""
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
        # TODO: USER — after your first manual login, fill in the selectors
        # below. You'll need:
        #   - the "Add to Cart" button selector for Best Buy's product page
        #   - the "Go to Cart" / "Checkout" flow selectors
        # This scaffold raises NotImplementedError so tests can exercise the
        # orchestrator against a FakeAdapter.
        raise NotImplementedError(
            "Best Buy cart flow: fill selectors in vendors/bestbuy/adapter.py. "
            "See tests/fixtures/bestbuy/ for what the add-to-cart HTML looks like."
        )

    async def proceed_to_review(self) -> dict[str, object]:
        # TODO: USER — navigate to checkout and parse the order-review page.
        # Required output fields (see core.pre_click_verifier.ReviewPageData):
        #   total_cents (int)
        #   quantity (int, must be 1)
        #   card_last4, card_exp_month, card_exp_year, card_brand
        #   ship_name, ship_street_number, ship_zip
        #   signals (ConditionSignals) — re-run parse_product_page on current URL
        raise NotImplementedError(
            "Best Buy review parse: fill in vendors/bestbuy/adapter.py"
        )

    async def place_order(self, token: ConfirmedPurchaseToken) -> CheckoutResult:
        # TODO: USER — click Best Buy's place-order button once token is verified.
        # Return CheckoutResult(success=True, order_number=...) on success.
        raise NotImplementedError(
            "Best Buy place-order: fill in vendors/bestbuy/adapter.py"
        )

    async def watch_order(self, order_number: str) -> str:
        raise NotImplementedError("Phase 5: order watcher")


def _extract_sku_from_url(url: str) -> str:
    """Best Buy SKU extractor.

    Handles two URL shapes:
      - Legacy: https://www.bestbuy.com/site/some-slug/6543210.p?...
      - Current: https://www.bestbuy.com/product/some-slug/J3P7TX6Z3H
    """
    m = re.search(r"/(\d+)\.p(?:\?|$)", url)
    if m:
        return m.group(1)
    m = re.search(r"/product/[^/]+/([A-Z0-9]+)(?:/|\?|$)", url)
    if m:
        return m.group(1)
    return url
