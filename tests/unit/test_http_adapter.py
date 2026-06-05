from __future__ import annotations

import httpx
import pytest
import respx

from gpuwatch.core.condition_verifier import ConditionSignals
from gpuwatch.vendors._http_adapter import ParsedListing, parse_product_page
from gpuwatch.vendors._selectors import Selectors

_GOOD_HTML = """
<html><head>
<script type="application/ld+json">
{"@type":"Product","name":"NVIDIA GeForce RTX 5090 FE",
 "offers":{"price":"1999.00","priceCurrency":"USD",
           "itemCondition":"https://schema.org/NewCondition",
           "availability":"https://schema.org/InStock",
           "seller":{"@type":"Organization","name":"Best Buy"}}}
</script></head><body>
<nav class="breadcrumb">Graphics Cards</nav>
<div class="sold-by">Best Buy</div>
</body></html>
"""

_SELECTORS = Selectors(
    title="h1", price=".price",
    availability=".avail", sold_by=".sold-by",
    breadcrumb=".breadcrumb",
)


def test_parses_jsonld_primary() -> None:
    r = parse_product_page(
        html=_GOOD_HTML,
        url="https://www.bestbuy.com/site/x.p",
        vendor="bestbuy",
        selectors=_SELECTORS,
        ships_from_default="Best Buy",
    )
    assert isinstance(r, ParsedListing)
    assert r.title == "NVIDIA GeForce RTX 5090 FE"
    assert r.price_cents == 199_900
    assert r.in_stock is True
    assert r.signals.jsonld_condition == "https://schema.org/NewCondition"
    assert r.signals.sold_by == "Best Buy"


def test_out_of_stock_parses_but_flags_oos() -> None:
    html = _GOOD_HTML.replace("InStock", "OutOfStock")
    r = parse_product_page(
        html=html, url="https://x", vendor="bestbuy",
        selectors=_SELECTORS, ships_from_default="Best Buy",
    )
    assert r.in_stock is False


def test_missing_jsonld_falls_back_to_dom() -> None:
    html = """
    <html><body>
    <h1>NVIDIA RTX 5090 Founders Edition</h1>
    <span class="price">$1,999.00</span>
    <div class="avail">In Stock</div>
    <div class="sold-by">Best Buy</div>
    <div class="breadcrumb">Graphics Cards</div>
    </body></html>
    """
    r = parse_product_page(
        html=html, url="https://x", vendor="bestbuy",
        selectors=_SELECTORS, ships_from_default="Best Buy",
    )
    assert r.price_cents == 199_900
    assert r.in_stock is True


def test_completely_unparseable_returns_none() -> None:
    r = parse_product_page(
        html="<html></html>", url="https://x", vendor="bestbuy",
        selectors=_SELECTORS, ships_from_default="Best Buy",
    )
    assert r is None
