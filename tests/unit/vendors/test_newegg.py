from __future__ import annotations

from pathlib import Path

from gpuwatch.core.condition_verifier import ConditionVerifier
from gpuwatch.vendors._http_adapter import parse_product_page
from gpuwatch.vendors._selectors import load_selectors
from gpuwatch.vendors.newegg.adapter import NeweggAdapter

FIX = Path(__file__).resolve().parents[2] / "fixtures" / "newegg"
SELECTORS = (
    Path(__file__).resolve().parents[3]
    / "src" / "gpuwatch" / "vendors" / "newegg" / "selectors.yaml"
)


def _parse(fixture: str):
    return parse_product_page(
        html=(FIX / fixture).read_text(encoding="utf-8"),
        url=f"https://www.newegg.com/p/N82E168141266{fixture[:3]}",
        vendor="newegg",
        selectors=load_selectors(SELECTORS),
        ships_from_default="Newegg",
    )


def test_in_stock_aib_parses() -> None:
    p = _parse("in_stock_5090_aib.html")
    assert p is not None
    assert p.in_stock is True
    assert p.price_cents == 279_999


def test_out_of_stock() -> None:
    p = _parse("out_of_stock.html")
    assert p is not None
    assert p.in_stock is False


def test_marketplace_rejected() -> None:
    p = _parse("marketplace_seller.html")
    assert p is not None
    assert not ConditionVerifier().verify(p.signals).passed


def test_refurbished_rejected() -> None:
    p = _parse("refurbished.html")
    assert p is not None
    assert not ConditionVerifier().verify(p.signals).passed


def test_adapter_name() -> None:
    assert NeweggAdapter.name == "newegg"
