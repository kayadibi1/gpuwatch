from __future__ import annotations

from pathlib import Path

from gpuwatch.core.condition_verifier import ConditionVerifier
from gpuwatch.vendors._http_adapter import parse_product_page
from gpuwatch.vendors._selectors import load_selectors
from gpuwatch.vendors.amazon.adapter import AmazonAdapter

FIX = Path(__file__).resolve().parents[2] / "fixtures" / "amazon"
SELECTORS = (
    Path(__file__).resolve().parents[3]
    / "src" / "gpuwatch" / "vendors" / "amazon" / "selectors.yaml"
)


def _parse(fixture: str):
    return parse_product_page(
        html=(FIX / fixture).read_text(encoding="utf-8"),
        url=f"https://www.amazon.com/dp/B0123456{fixture[:2]}",
        vendor="amazon",
        selectors=load_selectors(SELECTORS),
        ships_from_default="Amazon.com",
    )


def test_first_party_passes_verifier() -> None:
    p = _parse("first_party.html")
    assert p is not None
    assert ConditionVerifier().verify(p.signals).passed


def test_third_party_rejected() -> None:
    p = _parse("third_party.html")
    assert p is not None
    assert not ConditionVerifier().verify(p.signals).passed


def test_warehouse_rejected() -> None:
    p = _parse("warehouse.html")
    assert p is not None
    assert not ConditionVerifier().verify(p.signals).passed


def test_renewed_rejected() -> None:
    p = _parse("renewed.html")
    assert p is not None
    assert not ConditionVerifier().verify(p.signals).passed


def test_name() -> None:
    assert AmazonAdapter.name == "amazon"
