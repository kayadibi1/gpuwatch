from __future__ import annotations

from pathlib import Path

from gpuwatch.vendors._http_adapter import parse_product_page
from gpuwatch.vendors._selectors import load_selectors
from gpuwatch.vendors.gigabyte.adapter import GigabyteAdapter

FIX = Path(__file__).resolve().parents[2] / "fixtures" / "gigabyte"
SELECTORS = (
    Path(__file__).resolve().parents[3]
    / "src" / "gpuwatch" / "vendors" / "gigabyte" / "selectors.yaml"
)


def _parse(fixture: str):
    return parse_product_page(
        html=(FIX / fixture).read_text(encoding="utf-8"),
        url="https://www.gigabyte.com/Graphics-Card/GV-N5090AORUS-M-32GD",
        vendor="gigabyte",
        selectors=load_selectors(SELECTORS),
        ships_from_default="GIGABYTE",
    )


def test_in_stock_parses() -> None:
    p = _parse("in_stock.html")
    assert p is not None and p.in_stock is True


def test_out_of_stock() -> None:
    p = _parse("out_of_stock.html")
    assert p is not None and p.in_stock is False


def test_name() -> None:
    assert GigabyteAdapter.name == "gigabyte"
