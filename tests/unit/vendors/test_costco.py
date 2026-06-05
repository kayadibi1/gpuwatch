from __future__ import annotations

from pathlib import Path

from gpuwatch.core.condition_verifier import ConditionVerifier
from gpuwatch.vendors._http_adapter import parse_product_page
from gpuwatch.vendors._selectors import load_selectors
from gpuwatch.vendors.costco.adapter import CostcoAdapter

FIX = Path(__file__).resolve().parents[2] / "fixtures" / "costco"
SELECTORS = (
    Path(__file__).resolve().parents[3]
    / "src" / "gpuwatch" / "vendors" / "costco" / "selectors.yaml"
)


def _parse(fixture: str):
    return parse_product_page(
        html=(FIX / fixture).read_text(encoding="utf-8"),
        url=f"https://www.costco.com/rtx-5090.product.4000012345.html",
        vendor="costco",
        selectors=load_selectors(SELECTORS),
        ships_from_default="Costco",
    )


def test_in_stock_parses() -> None:
    p = _parse("in_stock.html")
    assert p is not None and p.in_stock is True
    assert p.price_cents == 249_999


def test_in_stock_passes_verifier() -> None:
    p = _parse("in_stock.html")
    assert p is not None
    assert ConditionVerifier().verify(p.signals).passed


def test_out_of_stock() -> None:
    p = _parse("out_of_stock.html")
    assert p is not None and p.in_stock is False


def test_sku_extractor() -> None:
    url = "https://www.costco.com/rtx-5090-oc.product.4000012345.html"
    from gpuwatch.vendors.costco.adapter import _sku
    assert _sku(url) == "4000012345"


def test_name() -> None:
    assert CostcoAdapter.name == "costco"
