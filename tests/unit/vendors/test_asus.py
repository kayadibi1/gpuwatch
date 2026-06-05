from __future__ import annotations

from pathlib import Path

from gpuwatch.vendors._http_adapter import parse_product_page
from gpuwatch.vendors._selectors import load_selectors
from gpuwatch.vendors.asus.adapter import AsusAdapter

FIX = Path(__file__).resolve().parents[2] / "fixtures" / "asus"
SELECTORS = (
    Path(__file__).resolve().parents[3]
    / "src" / "gpuwatch" / "vendors" / "asus" / "selectors.yaml"
)


def _parse(fixture: str):
    return parse_product_page(
        html=(FIX / fixture).read_text(encoding="utf-8"),
        url=f"https://www.asus.com/us/product/ROG-ASTRAL-RTX5090-O32G/",
        vendor="asus",
        selectors=load_selectors(SELECTORS),
        ships_from_default="ASUS",
    )


def test_in_stock_parses() -> None:
    p = _parse("in_stock.html")
    assert p is not None and p.in_stock is True


def test_out_of_stock() -> None:
    p = _parse("out_of_stock.html")
    assert p is not None and p.in_stock is False


def test_name() -> None:
    assert AsusAdapter.name == "asus"
