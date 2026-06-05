"""Pure-function guardrail enforcing invariants 1–5.

Safety caps are module-level constants. They cannot be raised via config.
A PR that attempts to raise them modifies source code, which is reviewable.

This function is deliberately pure:
- no I/O
- no time.now() (receives `now` as a parameter)
- no side effects

All inputs are values, all output is a Decision. The scheduler wires
`check()` to the DB repository's history-query and the current time. That
keeps the hot-path decision auditable.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Protocol

from gpuwatch.core.types import COUNTS_TOWARD_CAP, AttemptState

# Hard-coded caps. DO NOT raise these via config. See spec §5.
MAX_PER_TX_CENTS: int = 2_800_00
MAX_PER_24H_CENTS: int = 3_000_00
MAX_PURCHASES_PER_24H: int = 1
MAX_QUANTITY: int = 1


@dataclass(frozen=True, slots=True)
class ProposedPurchase:
    vendor: str
    amount_cents: int
    quantity: int = 1


class _HistoryItemProto(Protocol):
    """Shape of a history row expected by check(). Any object with these
    attributes works — keeps the function decoupled from the ORM model."""

    state: AttemptState
    amount_cents: int
    when: datetime


@dataclass(frozen=True, slots=True)
class GuardrailDecision:
    allowed: bool
    reason: str = ""


def check(
    proposed: ProposedPurchase,
    history: list[_HistoryItemProto],
    now: datetime,
) -> GuardrailDecision:
    """Return allow/deny for a proposed purchase.

    Arguments:
        proposed: what we're about to attempt.
        history: all purchase_attempt rows from DB (caller may prefilter to
            last 48h for efficiency; we only look at the last 24h anyway).
        now: current wall-clock time; injected for determinism in tests.
    """
    # Invariant 3: quantity cap.
    if proposed.quantity > MAX_QUANTITY:
        return GuardrailDecision(
            allowed=False,
            reason=f"quantity {proposed.quantity} exceeds MAX_QUANTITY={MAX_QUANTITY}",
        )

    # Invariant 1: per-tx cap.
    if proposed.amount_cents > MAX_PER_TX_CENTS:
        return GuardrailDecision(
            allowed=False,
            reason=(
                f"per-tx cap breach: ${proposed.amount_cents / 100:.2f} > "
                f"${MAX_PER_TX_CENTS / 100:.2f}"
            ),
        )

    window_start = now - timedelta(hours=24)
    relevant = [h for h in history if h.when >= window_start and h.state in COUNTS_TOWARD_CAP]

    # Invariant 4: max purchases per 24h.
    has_unknown = any(h.state is AttemptState.UNKNOWN for h in relevant)
    if has_unknown:
        return GuardrailDecision(
            allowed=False,
            reason=(
                "prior purchase in UNKNOWN state — MANUAL RESET required "
                "(`python -m gpuwatch reset-hold --confirm-no-duplicate`)"
            ),
        )
    if len(relevant) >= MAX_PURCHASES_PER_24H:
        return GuardrailDecision(
            allowed=False,
            reason=(
                f"already {len(relevant)} purchase(s) in past 24h "
                f"(cap={MAX_PURCHASES_PER_24H})"
            ),
        )

    # Invariant 2: spend cap per 24h (including this proposed purchase).
    prior_spend = sum(h.amount_cents for h in relevant)
    projected = prior_spend + proposed.amount_cents
    if projected > MAX_PER_24H_CENTS:
        return GuardrailDecision(
            allowed=False,
            reason=(
                f"24h spend cap breach: ${prior_spend / 100:.2f} prior + "
                f"${proposed.amount_cents / 100:.2f} proposed = "
                f"${projected / 100:.2f} > ${MAX_PER_24H_CENTS / 100:.2f}"
            ),
        )

    return GuardrailDecision(allowed=True)
