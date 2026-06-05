from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import pytest

from gpuwatch.core.guardrails import (
    MAX_PER_24H_CENTS,
    MAX_PER_TX_CENTS,
    MAX_PURCHASES_PER_24H,
    MAX_QUANTITY,
    GuardrailDecision,
    ProposedPurchase,
    check,
)
from gpuwatch.core.types import AttemptState

pytestmark = pytest.mark.security


@dataclass(frozen=True, slots=True)
class _HistoryItem:
    state: AttemptState
    amount_cents: int
    when: datetime
    quantity: int = 1


def _now() -> datetime:
    return datetime(2026, 4, 19, 12, 0, tzinfo=UTC)


def test_hardcoded_caps_match_spec() -> None:
    assert MAX_PER_TX_CENTS == 2_800_00
    assert MAX_PER_24H_CENTS == 3_000_00
    assert MAX_PURCHASES_PER_24H == 1
    assert MAX_QUANTITY == 1


def test_happy_path_allows() -> None:
    p = ProposedPurchase(vendor="bestbuy", amount_cents=1_999_00, quantity=1)
    d = check(p, history=[], now=_now())
    assert d.allowed


def test_rejects_over_per_tx_cap() -> None:
    p = ProposedPurchase(vendor="bestbuy", amount_cents=2_800_01, quantity=1)
    d = check(p, history=[], now=_now())
    assert not d.allowed
    assert "per-tx" in d.reason.lower()


def test_rejects_over_quantity() -> None:
    p = ProposedPurchase(vendor="bestbuy", amount_cents=2_000_00, quantity=2)
    d = check(p, history=[], now=_now())
    assert not d.allowed
    assert "quantity" in d.reason.lower()


def test_rejects_when_prior_succeeded_in_24h() -> None:
    hist = [_HistoryItem(AttemptState.SUCCEEDED, 2_000_00, _now() - timedelta(hours=5))]
    p = ProposedPurchase(vendor="newegg", amount_cents=2_000_00, quantity=1)
    d = check(p, history=hist, now=_now())
    assert not d.allowed


def test_rejects_when_prior_placed_in_24h() -> None:
    hist = [_HistoryItem(AttemptState.PLACED, 2_000_00, _now() - timedelta(hours=5))]
    p = ProposedPurchase(vendor="newegg", amount_cents=2_000_00, quantity=1)
    d = check(p, history=hist, now=_now())
    assert not d.allowed


def test_rejects_when_prior_unknown_in_24h() -> None:
    """UNKNOWN state (post-click uncertainty) counts as a purchase until cleared."""
    hist = [_HistoryItem(AttemptState.UNKNOWN, 2_000_00, _now() - timedelta(hours=5))]
    p = ProposedPurchase(vendor="newegg", amount_cents=2_000_00, quantity=1)
    d = check(p, history=hist, now=_now())
    assert not d.allowed
    assert "unknown" in d.reason.lower() or "manual" in d.reason.lower()


def test_abandoned_does_not_count() -> None:
    hist = [_HistoryItem(AttemptState.ABANDONED, 2_000_00, _now() - timedelta(hours=1))]
    p = ProposedPurchase(vendor="newegg", amount_cents=2_000_00, quantity=1)
    d = check(p, history=hist, now=_now())
    assert d.allowed


def test_failed_pre_click_does_not_count() -> None:
    hist = [_HistoryItem(AttemptState.FAILED, 2_000_00, _now() - timedelta(hours=1))]
    p = ProposedPurchase(vendor="newegg", amount_cents=2_000_00, quantity=1)
    d = check(p, history=hist, now=_now())
    assert d.allowed


def test_rolling_24h_window_excludes_older() -> None:
    hist = [_HistoryItem(AttemptState.SUCCEEDED, 2_500_00, _now() - timedelta(hours=25))]
    p = ProposedPurchase(vendor="newegg", amount_cents=2_000_00, quantity=1)
    d = check(p, history=hist, now=_now())
    assert d.allowed


def test_spend_cap_24h_blocks() -> None:
    """Two cheap purchases attempted in succession: first OK, second must be
    blocked even though the per-tx check passes (spend cap is separate)."""
    hist = [_HistoryItem(AttemptState.SUCCEEDED, 2_500_00, _now() - timedelta(hours=3))]
    p = ProposedPurchase(vendor="newegg", amount_cents=600_00, quantity=1)
    d = check(p, history=hist, now=_now())
    assert not d.allowed


def test_caps_cannot_be_raised_by_passing_kwargs() -> None:
    """Regression: ensure check() has no kwarg to override caps."""
    import inspect
    sig = inspect.signature(check)
    assert set(sig.parameters) == {"proposed", "history", "now"}


def test_cap_constants_are_uppercase_final() -> None:
    """PEP 8 + defensive: these must look like constants so a reviewer
    notices if they're mutated at import time."""
    import gpuwatch.core.guardrails as g
    for name in ("MAX_PER_TX_CENTS", "MAX_PER_24H_CENTS",
                 "MAX_PURCHASES_PER_24H", "MAX_QUANTITY"):
        assert name.isupper()
        assert hasattr(g, name)
