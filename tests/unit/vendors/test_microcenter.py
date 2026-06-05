from __future__ import annotations

from pathlib import Path

from gpuwatch.core.condition_verifier import ConditionVerifier
from gpuwatch.vendors._http_adapter import parse_product_page
from gpuwatch.vendors._selectors import load_selectors
from gpuwatch.vendors.microcenter.adapter import MicroCenterAdapter

FIX = Path(__file__).resolve().parents[2] / "fixtures" / "microcenter"
SELECTORS = (
    Path(__file__).resolve().parents[3]
    / "src" / "gpuwatch" / "vendors" / "microcenter" / "selectors.yaml"
)


def _parse(fixture: str):
    return parse_product_page(
        html=(FIX / fixture).read_text(encoding="utf-8"),
        url=f"https://www.microcenter.com/product/67345/{fixture[:5]}",
        vendor="microcenter",
        selectors=load_selectors(SELECTORS),
        ships_from_default="Micro Center",
    )


def test_in_stock_parses() -> None:
    p = _parse("in_stock.html")
    assert p is not None and p.in_stock is True
    assert p.price_cents == 214_999


def test_out_of_stock() -> None:
    p = _parse("out_of_stock.html")
    assert p is not None and p.in_stock is False


def test_open_box_rejected() -> None:
    p = _parse("open_box.html")
    assert p is not None
    assert not ConditionVerifier().verify(p.signals).passed


def test_name() -> None:
    assert MicroCenterAdapter.name == "microcenter"
