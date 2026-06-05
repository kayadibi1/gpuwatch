from __future__ import annotations

from pathlib import Path

from gpuwatch.core.condition_verifier import ConditionVerifier
from gpuwatch.vendors._http_adapter import parse_product_page
from gpuwatch.vendors._selectors import load_selectors
from gpuwatch.vendors.walmart.adapter import WalmartAdapter

FIX = Path(__file__).resolve().parents[2] / "fixtures" / "walmart"
SELECTORS = (
    Path(__file__).resolve().parents[3]
    / "src" / "gpuwatch" / "vendors" / "walmart" / "selectors.yaml"
)


def _parse(fixture: str):
    return parse_product_page(
        html=(FIX / fixture).read_text(encoding="utf-8"),
        url=f"https://www.walmart.com/ip/some-slug/9876543{fixture[:2]}",
        vendor="walmart",
        selectors=load_selectors(SELECTORS),
        ships_from_default="Walmart.com",
    )


def test_first_party_passes_verifier() -> None:
    p = _parse("first_party.html")
    assert p is not None
    assert ConditionVerifier().verify(p.signals).passed


def test_third_party_rejected() -> None:
    p = _parse("third_party.html")
    assert p is not None
    assert not ConditionVerifier().verify(p.signals).passed


def test_out_of_stock_parses() -> None:
    p = _parse("out_of_stock.html")
    assert p is not None and p.in_stock is False


def test_sku_extractor() -> None:
    url = "https://www.walmart.com/ip/NVIDIA-GeForce-RTX-5090/123456789"
    from gpuwatch.vendors.walmart.adapter import _sku
    assert _sku(url) == "123456789"


def test_name() -> None:
    assert WalmartAdapter.name == "walmart"
