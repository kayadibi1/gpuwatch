from __future__ import annotations

from pathlib import Path

from gpuwatch.vendors._http_adapter import parse_product_page
from gpuwatch.vendors._selectors import load_selectors
from gpuwatch.vendors.zotac.adapter import ZotacAdapter

FIX = Path(__file__).resolve().parents[2] / "fixtures" / "zotac"
SELECTORS = (
    Path(__file__).resolve().parents[3]
    / "src" / "gpuwatch" / "vendors" / "zotac" / "selectors.yaml"
)


def _parse(fixture: str):
    return parse_product_page(
        html=(FIX / fixture).read_text(encoding="utf-8"),
        url="https://www.zotac.com/us/product/graphics_card/zotac-gaming-geforce-rtx-5090-amp-extreme-airo",
        vendor="zotac",
        selectors=load_selectors(SELECTORS),
        ships_from_default="ZOTAC",
    )


def test_in_stock_parses() -> None:
    p = _parse("in_stock.html")
    assert p is not None and p.in_stock is True


def test_out_of_stock() -> None:
    p = _parse("out_of_stock.html")
    assert p is not None and p.in_stock is False


def test_name() -> None:
    assert ZotacAdapter.name == "zotac"
