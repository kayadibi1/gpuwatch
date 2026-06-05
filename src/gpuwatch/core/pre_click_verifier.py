"""Pre-click verifier - the last-mile gate before place_order.

Checks, in order:

  - Condition (re-verify on the review page)
  - Quantity == 1
  - Price <= MAX_PER_TX_CENTS
  - Payment card matches config (last4 + exp_month + exp_year + brand)
  - Shipping address matches config (zip + street_number + name)

Pure function: no I/O. Inputs are values (from config + adapter parse),
output is a VerifierResult-like pass/fail + reason.
"""
from __future__ import annotations

from dataclasses import dataclass

from pydantic import BaseModel

from gpuwatch.core.condition_verifier import ConditionSignals, ConditionVerifier
from gpuwatch.core.guardrails import MAX_PER_TX_CENTS, MAX_QUANTITY


@dataclass(frozen=True, slots=True)
class ExpectedPayment:
    card_last4: str
    card_exp_month: int
    card_exp_year: int
    card_brand: str  # visa | mastercard | amex | discover


@dataclass(frozen=True, slots=True)
class ExpectedShipTo:
    # `names` is a tuple of acceptable names. The review-page ship-to
    # must match any one of them (case-insensitive, trimmed). Used when
    # the user has vendor accounts under multiple names but all shipping
    # to the same physical address.
    names: tuple[str, ...]
    street_number: str
    zip: str

    @classmethod
    def of(
        cls,
        name: str | list[str] | tuple[str, ...],
        street_number: str,
        zip: str,
    ) -> "ExpectedShipTo":
        if isinstance(name, str):
            names = (name,)
        else:
            names = tuple(name)
        return cls(names=names, street_number=street_number, zip=zip)


class ReviewPageData(BaseModel):
    """Fields parsed from the vendor's order-review page."""

    total_cents: int
    quantity: int
    card_last4: str | None
    card_exp_month: int | None
    card_exp_year: int | None
    card_brand: str | None
    ship_name: str | None
    ship_street_number: str | None
    ship_zip: str | None
    signals: ConditionSignals


@dataclass(frozen=True, slots=True)
class PreClickResult:
    passed: bool
    reason: str = ""


class PreClickVerifier:
    def __init__(self, condition_verifier: ConditionVerifier | None = None) -> None:
        self._condition = condition_verifier or ConditionVerifier()

    def verify(
        self,
        *,
        payment: ExpectedPayment,
        ship_to: ExpectedShipTo,
        review: ReviewPageData,
    ) -> PreClickResult:
        # Condition re-verify first - catches SKU substitution between detection
        # and review page.
        cond_res = self._condition.verify(review.signals)
        if not cond_res.passed:
            return PreClickResult(
                passed=False,
                reason=f"condition failed at review page: {cond_res.reject_reason}",
            )

        # Quantity.
        if review.quantity != MAX_QUANTITY:
            return PreClickResult(
                passed=False,
                reason=f"quantity {review.quantity} != {MAX_QUANTITY}",
            )

        # Price cap.
        if review.total_cents > MAX_PER_TX_CENTS:
            return PreClickResult(
                passed=False,
                reason=(
                    f"price ${review.total_cents/100:.2f} exceeds per-tx cap "
                    f"${MAX_PER_TX_CENTS/100:.2f}"
                ),
            )

        # Card: all three fields must be present and match.
        if review.card_last4 is None or review.card_exp_month is None \
                or review.card_exp_year is None or review.card_brand is None:
            return PreClickResult(
                passed=False,
                reason="review page missing one or more card fields",
            )
        if review.card_last4 != payment.card_last4:
            return PreClickResult(passed=False, reason="card_last4 mismatch")
        if review.card_exp_month != payment.card_exp_month:
            return PreClickResult(passed=False, reason="card_exp_month mismatch")
        if review.card_exp_year != payment.card_exp_year:
            return PreClickResult(passed=False, reason="card_exp_year mismatch")
        if (review.card_brand or "").strip().lower() != payment.card_brand.strip().lower():
            return PreClickResult(passed=False, reason="card_brand mismatch")

        # Ship-to: all three fields must be present and match (trimmed, case-insensitive name).
        if review.ship_name is None or review.ship_street_number is None \
                or review.ship_zip is None:
            return PreClickResult(
                passed=False,
                reason="review page missing one or more ship_to fields",
            )
        if review.ship_zip.strip() != ship_to.zip.strip():
            return PreClickResult(passed=False, reason="ship_zip mismatch")
        if review.ship_street_number.strip() != ship_to.street_number.strip():
            return PreClickResult(passed=False, reason="ship_street_number mismatch")
        expected_names = {n.strip().casefold() for n in ship_to.names}
        if review.ship_name.strip().casefold() not in expected_names:
            return PreClickResult(
                passed=False,
                reason=f"ship_name {review.ship_name!r} not in accepted names",
            )

        return PreClickResult(passed=True)
