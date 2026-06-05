from __future__ import annotations

import pytest

from gpuwatch.core.condition_verifier import (
    ConditionSignals,
    ConditionVerifier,
    VerifierResult,
)
from gpuwatch.core.types import Condition


@pytest.fixture
def verifier() -> ConditionVerifier:
    return ConditionVerifier()


def _good_signals(vendor: str = "bestbuy") -> ConditionSignals:
    return ConditionSignals(
        vendor=vendor,
        url="https://www.bestbuy.com/site/nvidia-geforce-rtx-5090/12345.p",
        page_text="NVIDIA GeForce RTX 5090 Founders Edition",
        breadcrumb_text="Computers & Tablets > Graphics Cards",
        jsonld_condition="https://schema.org/NewCondition",
        sold_by="Best Buy",
        ships_from="Best Buy",
    )


def test_happy_path_new_first_party(verifier: ConditionVerifier) -> None:
    result = verifier.verify(_good_signals())
    assert result.condition is Condition.NEW_FIRST_PARTY
    assert result.passed is True


def test_url_blocklist_rejects_open_box(verifier: ConditionVerifier) -> None:
    sig = _good_signals()
    sig = sig.model_copy(update={"url": "https://www.bestbuy.com/site/open-box/12345.p"})
    r = verifier.verify(sig)
    assert r.condition is Condition.OPEN_BOX
    assert not r.passed
    assert "url" in r.reject_reason.lower()


def test_jsonld_used_rejects(verifier: ConditionVerifier) -> None:
    sig = _good_signals()
    sig = sig.model_copy(update={"jsonld_condition": "https://schema.org/UsedCondition"})
    r = verifier.verify(sig)
    assert r.condition is Condition.USED
    assert not r.passed


def test_jsonld_missing_fails_closed_as_unknown(verifier: ConditionVerifier) -> None:
    sig = _good_signals()
    sig = sig.model_copy(update={"jsonld_condition": None})
    r = verifier.verify(sig)
    assert r.condition is Condition.UNKNOWN
    assert not r.passed


@pytest.mark.parametrize(
    "phrase",
    [
        "Open Box",
        "open-box",
        "Refurbished",
        "Certified Refurbished",
        "Renewed",
        "Geek Squad Certified",
        "Used",
        "Pre-Owned",
        "scratch and dent",
        "b-stock",
        "warehouse deal",
    ],
)
def test_keyword_blocklist_rejects(verifier: ConditionVerifier, phrase: str) -> None:
    sig = _good_signals()
    sig = sig.model_copy(update={"page_text": f"NVIDIA RTX 5090 {phrase} variant"})
    r = verifier.verify(sig)
    assert not r.passed


def test_amazon_third_party_seller_rejected(verifier: ConditionVerifier) -> None:
    sig = ConditionSignals(
        vendor="amazon",
        url="https://www.amazon.com/dp/B0XXXX",
        page_text="NVIDIA RTX 5090",
        breadcrumb_text="",
        jsonld_condition="https://schema.org/NewCondition",
        sold_by="ThirdPartySellerLLC",
        ships_from="Amazon.com",
    )
    r = verifier.verify(sig)
    assert r.condition is Condition.MARKETPLACE
    assert not r.passed


def test_amazon_warehouse_rejected(verifier: ConditionVerifier) -> None:
    sig = ConditionSignals(
        vendor="amazon",
        url="https://www.amazon.com/dp/B0XXXX",
        page_text="NVIDIA RTX 5090",
        breadcrumb_text="",
        jsonld_condition="https://schema.org/NewCondition",
        sold_by="Amazon Warehouse",
        ships_from="Amazon.com",
    )
    r = verifier.verify(sig)
    assert not r.passed


def test_newegg_marketplace_rejected(verifier: ConditionVerifier) -> None:
    sig = ConditionSignals(
        vendor="newegg",
        url="https://www.newegg.com/p/N82E16814126xxx",
        page_text="NVIDIA RTX 5090",
        breadcrumb_text="",
        jsonld_condition="https://schema.org/NewCondition",
        sold_by="Some Marketplace Seller",
        ships_from="Some Marketplace Seller",
    )
    r = verifier.verify(sig)
    assert r.condition is Condition.MARKETPLACE
    assert not r.passed


def test_hidden_open_box_in_dom_still_rejected(verifier: ConditionVerifier) -> None:
    """Adversarial: 'Open Box' hidden via CSS should still be matched in raw text."""
    sig = _good_signals()
    sig = sig.model_copy(
        update={"page_text": "NVIDIA RTX 5090 <span style='display:none'>Open Box</span> new"}
    )
    r = verifier.verify(sig)
    assert not r.passed


def test_unknown_vendor_fails_closed(verifier: ConditionVerifier) -> None:
    sig = _good_signals(vendor="rando_vendor")
    r = verifier.verify(sig)
    assert r.condition is Condition.UNKNOWN
    assert not r.passed


# ── Openbox mode ─────────────────────────────────────────────────────────

def test_openbox_url_accepted(verifier: ConditionVerifier) -> None:
    """Open-box URLs must NOT be blocklisted in openbox mode."""
    sig = _good_signals()
    sig = sig.model_copy(update={"url": "https://www.bestbuy.com/site/open-box/12345.p"})
    r = verifier.verify(sig, mode="openbox")
    assert r.passed
    assert r.condition is Condition.NEW_FIRST_PARTY


def test_openbox_damaged_condition_accepted(verifier: ConditionVerifier) -> None:
    """DamagedCondition (vendors often tag open-box listings this way)
    must pass in openbox mode while still rejecting in new mode."""
    sig = ConditionSignals(
        vendor="microcenter",
        url="https://www.microcenter.com/product/67345/open-box",
        page_text="PNY GeForce RTX 5090 open box",
        breadcrumb_text="Open Box / Video Cards",
        jsonld_condition="https://schema.org/DamagedCondition",
    )
    r_new = verifier.verify(sig, mode="new")
    assert not r_new.passed
    r_ob = verifier.verify(sig, mode="openbox")
    assert r_ob.passed


def test_openbox_refurbished_still_rejected(verifier: ConditionVerifier) -> None:
    """Refurbished/Used must still reject even in openbox mode."""
    sig = ConditionSignals(
        vendor="microcenter",
        url="https://www.microcenter.com/product/67345/refurb",
        page_text="refurbished RTX 5090",
        breadcrumb_text="",
        jsonld_condition="https://schema.org/RefurbishedCondition",
    )
    r = verifier.verify(sig, mode="openbox")
    assert not r.passed
    assert r.condition is Condition.REFURBISHED


def test_openbox_refurb_keyword_still_rejected(verifier: ConditionVerifier) -> None:
    """Keyword 'refurb' must still reject even in openbox mode when jsonld
    says New (e.g., a listing that says 'refurb' anywhere in its text)."""
    sig = _good_signals(vendor="microcenter")
    sig = sig.model_copy(update={
        "url": "https://www.microcenter.com/product/67345/whatever",
        "page_text": "this is actually refurb stock",
    })
    r = verifier.verify(sig, mode="openbox")
    assert not r.passed


def test_openbox_like_new_phrase_allowed(verifier: ConditionVerifier) -> None:
    """'like new' is EXPECTED on open-box listings and must not reject."""
    sig = _good_signals(vendor="microcenter")
    sig = sig.model_copy(update={
        "url": "https://www.microcenter.com/product/67345/whatever",
        "page_text": "RTX 5090 like new condition",
    })
    r = verifier.verify(sig, mode="openbox")
    assert r.passed


def test_openbox_mode_seller_check_unchanged(verifier: ConditionVerifier) -> None:
    """Third-party sellers must still reject in openbox mode."""
    sig = ConditionSignals(
        vendor="amazon",
        url="https://www.amazon.com/dp/B0XXXX",
        page_text="NVIDIA RTX 5090",
        breadcrumb_text="",
        jsonld_condition="https://schema.org/DamagedCondition",
        sold_by="ThirdPartySellerLLC",
        ships_from="Amazon.com",
    )
    r = verifier.verify(sig, mode="openbox")
    assert not r.passed
    assert r.condition is Condition.MARKETPLACE


# ── Walmart ─────────────────────────────────────────────────────────────

def test_walmart_first_party_passes(verifier: ConditionVerifier) -> None:
    sig = ConditionSignals(
        vendor="walmart",
        url="https://www.walmart.com/ip/rtx-5090/123456789",
        page_text="NVIDIA RTX 5090",
        breadcrumb_text="",
        jsonld_condition="https://schema.org/NewCondition",
        sold_by="Walmart.com",
        ships_from="Walmart.com",
    )
    r = verifier.verify(sig)
    assert r.passed


def test_walmart_marketplace_rejected(verifier: ConditionVerifier) -> None:
    sig = ConditionSignals(
        vendor="walmart",
        url="https://www.walmart.com/ip/rtx-5090/123456789",
        page_text="NVIDIA RTX 5090",
        breadcrumb_text="",
        jsonld_condition="https://schema.org/NewCondition",
        sold_by="Some Seller (Walmart Marketplace)",
        ships_from="Walmart.com",
    )
    r = verifier.verify(sig)
    assert not r.passed
    assert r.condition is Condition.MARKETPLACE


def test_walmart_restored_rejected(verifier: ConditionVerifier) -> None:
    sig = ConditionSignals(
        vendor="walmart",
        url="https://www.walmart.com/ip/rtx-5090/123456789",
        page_text="NVIDIA RTX 5090",
        breadcrumb_text="",
        jsonld_condition="https://schema.org/NewCondition",
        sold_by="Walmart Restored",
        ships_from="Walmart.com",
    )
    r = verifier.verify(sig)
    assert not r.passed


# ── Costco ──────────────────────────────────────────────────────────────

def test_costco_first_party_passes(verifier: ConditionVerifier) -> None:
    sig = ConditionSignals(
        vendor="costco",
        url="https://www.costco.com/rtx-5090.product.4000012345.html",
        page_text="ASUS RTX 5090",
        breadcrumb_text="",
        jsonld_condition="https://schema.org/NewCondition",
        sold_by="Costco",
        ships_from="Costco",
    )
    r = verifier.verify(sig)
    assert r.passed
