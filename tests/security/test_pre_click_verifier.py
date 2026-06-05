from __future__ import annotations

import pytest

from gpuwatch.core.condition_verifier import ConditionSignals, ConditionVerifier
from gpuwatch.core.pre_click_verifier import (
    ExpectedPayment,
    ExpectedShipTo,
    PreClickVerifier,
    ReviewPageData,
)

pytestmark = pytest.mark.security

_GOOD_PAY = ExpectedPayment(
    card_last4="4242", card_exp_month=12, card_exp_year=2030, card_brand="visa",
)
_GOOD_SHIP = ExpectedShipTo.of(name="Sidar", street_number="123", zip="94107")


def _good_review(**override) -> ReviewPageData:
    data = dict(
        total_cents=199_999,
        quantity=1,
        card_last4="4242", card_exp_month=12, card_exp_year=2030, card_brand="visa",
        ship_name="Sidar", ship_street_number="123", ship_zip="94107",
        signals=ConditionSignals(
            vendor="bestbuy", url="https://bestbuy.com/site/x.p",
            page_text="NVIDIA RTX 5090 FE", breadcrumb_text="Graphics",
            jsonld_condition="https://schema.org/NewCondition",
            sold_by="Best Buy", ships_from="Best Buy",
        ),
    )
    data.update(override)
    return ReviewPageData(**data)


@pytest.fixture
def verifier() -> PreClickVerifier:
    return PreClickVerifier(condition_verifier=ConditionVerifier())


def test_happy_path_passes(verifier: PreClickVerifier) -> None:
    r = verifier.verify(payment=_GOOD_PAY, ship_to=_GOOD_SHIP, review=_good_review())
    assert r.passed


def test_card_last4_mismatch_rejected(verifier: PreClickVerifier) -> None:
    r = verifier.verify(
        payment=_GOOD_PAY, ship_to=_GOOD_SHIP,
        review=_good_review(card_last4="9999"),
    )
    assert not r.passed
    assert "card_last4" in r.reason


def test_card_exp_mismatch_rejected(verifier: PreClickVerifier) -> None:
    r = verifier.verify(
        payment=_GOOD_PAY, ship_to=_GOOD_SHIP,
        review=_good_review(card_exp_month=1),
    )
    assert not r.passed


def test_card_brand_mismatch_rejected(verifier: PreClickVerifier) -> None:
    r = verifier.verify(
        payment=_GOOD_PAY, ship_to=_GOOD_SHIP,
        review=_good_review(card_brand="mastercard"),
    )
    assert not r.passed


def test_brand_case_insensitive_match(verifier: PreClickVerifier) -> None:
    r = verifier.verify(
        payment=_GOOD_PAY, ship_to=_GOOD_SHIP,
        review=_good_review(card_brand="VISA"),
    )
    assert r.passed


def test_ship_zip_mismatch_rejected(verifier: PreClickVerifier) -> None:
    r = verifier.verify(
        payment=_GOOD_PAY, ship_to=_GOOD_SHIP,
        review=_good_review(ship_zip="90210"),
    )
    assert not r.passed
    assert "zip" in r.reason.lower()


def test_ship_street_number_mismatch_rejected(verifier: PreClickVerifier) -> None:
    r = verifier.verify(
        payment=_GOOD_PAY, ship_to=_GOOD_SHIP,
        review=_good_review(ship_street_number="456"),
    )
    assert not r.passed


def test_ship_name_mismatch_rejected(verifier: PreClickVerifier) -> None:
    r = verifier.verify(
        payment=_GOOD_PAY, ship_to=_GOOD_SHIP,
        review=_good_review(ship_name="Someone Else"),
    )
    assert not r.passed


def test_quantity_not_1_rejected(verifier: PreClickVerifier) -> None:
    r = verifier.verify(
        payment=_GOOD_PAY, ship_to=_GOOD_SHIP,
        review=_good_review(quantity=2),
    )
    assert not r.passed


def test_price_over_cap_rejected(verifier: PreClickVerifier) -> None:
    r = verifier.verify(
        payment=_GOOD_PAY, ship_to=_GOOD_SHIP,
        review=_good_review(total_cents=2_800_01),
    )
    assert not r.passed
    assert "cap" in r.reason.lower() or "price" in r.reason.lower()


def test_condition_reverify_rejects_open_box(verifier: PreClickVerifier) -> None:
    open_box_sig = ConditionSignals(
        vendor="bestbuy", url="https://bestbuy.com/site/open-box/x.p",
        page_text="Open Box", breadcrumb_text="",
        jsonld_condition="https://schema.org/NewCondition",  # URL blocks first
        sold_by="Best Buy", ships_from="Best Buy",
    )
    r = verifier.verify(
        payment=_GOOD_PAY, ship_to=_GOOD_SHIP,
        review=_good_review(signals=open_box_sig),
    )
    assert not r.passed
    assert "condition" in r.reason.lower()


def test_missing_card_fields_rejected(verifier: PreClickVerifier) -> None:
    """Pre-click must see all three card signals or refuse."""
    r = verifier.verify(
        payment=_GOOD_PAY, ship_to=_GOOD_SHIP,
        review=_good_review(card_exp_month=None),
    )
    assert not r.passed


def test_name_case_insensitive_and_trimmed(verifier: PreClickVerifier) -> None:
    r = verifier.verify(
        payment=_GOOD_PAY, ship_to=_GOOD_SHIP,
        review=_good_review(ship_name="  SIDAR  "),
    )
    assert r.passed


def test_multi_name_list_accepts_any_entry(verifier: PreClickVerifier) -> None:
    """User has vendor accounts under multiple names — review name can be any."""
    multi = ExpectedShipTo.of(
        name=["Sidar Aslanoglu", "Mark Sola", "Mehmet Aslanoglu"],
        street_number="123", zip="94107",
    )
    for n in ("Sidar Aslanoglu", "Mark Sola", "MARK SOLA", "mehmet aslanoglu"):
        r = verifier.verify(
            payment=_GOOD_PAY, ship_to=multi, review=_good_review(ship_name=n),
        )
        assert r.passed, f"expected {n} to pass"


def test_multi_name_list_rejects_unknown(verifier: PreClickVerifier) -> None:
    multi = ExpectedShipTo.of(
        name=["Sidar Aslanoglu", "Mark Sola"],
        street_number="123", zip="94107",
    )
    r = verifier.verify(
        payment=_GOOD_PAY, ship_to=multi,
        review=_good_review(ship_name="Someone Else"),
    )
    assert not r.passed
    assert "ship_name" in r.reason.lower()
