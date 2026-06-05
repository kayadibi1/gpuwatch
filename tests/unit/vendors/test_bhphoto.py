from __future__ import annotations

from pathlib import Path

from gpuwatch.core.condition_verifier import ConditionVerifier
from gpuwatch.vendors._http_adapter import parse_product_page
from gpuwatch.vendors._selectors import load_selectors
from gpuwatch.vendors.bhphoto.adapter import BhPhotoAdapter

FIX = Path(__file__).resolve().parents[2] / "fixtures" / "bhphoto"
SELECTORS = (
    Path(__file__).resolve().parents[3]
    / "src" / "gpuwatch" / "vendors" / "bhphoto" / "selectors.yaml"
)


def _parse(fixture: str):
    return parse_product_page(
        html=(FIX / fixture).read_text(encoding="utf-8"),
        url=f"https://www.bhphotovideo.com/c/product/1234567-REG/{fixture}.html",
        vendor="bhphoto",
        selectors=load_selectors(SELECTORS),
        ships_from_default="B&H Photo Video",
    )


def test_in_stock_parses() -> None:
    p = _parse("in_stock_5090.html")
    assert p is not None
    assert p.in_stock is True
    assert p.price_cents == 249_900


def test_out_of_stock() -> None:
    p = _parse("out_of_stock.html")
    assert p is not None
    assert p.in_stock is False


def test_used_rejected() -> None:
    p = _parse("used_variant.html")
    assert p is not None
    assert not ConditionVerifier().verify(p.signals).passed


def test_adapter_name() -> None:
    assert BhPhotoAdapter.name == "bhphoto"
