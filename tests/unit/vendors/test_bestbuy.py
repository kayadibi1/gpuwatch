from __future__ import annotations

from pathlib import Path

import pytest

from gpuwatch.core.condition_verifier import ConditionVerifier
from gpuwatch.core.types import Condition
from gpuwatch.vendors._http_adapter import parse_product_page
from gpuwatch.vendors._selectors import load_selectors
from gpuwatch.vendors.bestbuy.adapter import BestBuyAdapter

FIX = Path(__file__).resolve().parents[2] / "fixtures" / "bestbuy"
SELECTORS_PATH = (
    Path(__file__).resolve().parents[3]
    / "src" / "gpuwatch" / "vendors" / "bestbuy" / "selectors.yaml"
)


def _parse(fixture: str):
    html = (FIX / fixture).read_text(encoding="utf-8")
    selectors = load_selectors(SELECTORS_PATH)
    return parse_product_page(
        html=html,
        url=f"https://www.bestbuy.com/site/{fixture}.p",
        vendor="bestbuy",
        selectors=selectors,
        ships_from_default="Best Buy",
    )


def test_in_stock_5090_parses() -> None:
    p = _parse("in_stock_5090_fe.html")
    assert p is not None
    assert p.in_stock is True
    assert p.price_cents == 199_999
    assert "5090" in p.title


def test_out_of_stock_flagged() -> None:
    p = _parse("out_of_stock.html")
    assert p is not None
    assert p.in_stock is False


def test_open_box_rejected_by_condition_verifier() -> None:
    p = _parse("open_box_variant.html")
    assert p is not None
    r = ConditionVerifier().verify(p.signals)
    assert not r.passed
    assert r.condition is not Condition.NEW_FIRST_PARTY


def test_marketplace_seller_rejected() -> None:
    p = _parse("marketplace_seller.html")
    assert p is not None
    r = ConditionVerifier().verify(p.signals)
    assert not r.passed


def test_adapter_class_registered_with_name() -> None:
    assert BestBuyAdapter.name == "bestbuy"
