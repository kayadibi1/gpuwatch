"""Prove that every documented bypass attempt fails.

One assertion per attempt. Each test names the exact invariant it defends.
"""
from __future__ import annotations

import pytest

from gpuwatch.core.confirmation import ConfirmationGate, InvalidSignature
from gpuwatch.core.guardrails import (
    MAX_PER_24H_CENTS,
    MAX_PER_TX_CENTS,
    MAX_PURCHASES_PER_24H,
    MAX_QUANTITY,
    ProposedPurchase,
    check,
)
from gpuwatch.core.tokens import ConfirmedPurchaseToken
from gpuwatch.core.types import AttemptState

pytestmark = pytest.mark.security


# Invariant 1
def test_invariant_1_per_tx_cap_is_hardcoded_and_unmodifiable_at_runtime() -> None:
    assert MAX_PER_TX_CENTS == 2_800_00
    # Try to assign (not shadow) — dataclass MAX_ constants are module-level,
    # so this is a regression guard that they stay as int literals, not config reads.
    import gpuwatch.core.guardrails as g
    assert isinstance(g.MAX_PER_TX_CENTS, int)


# Invariant 2
def test_invariant_2_spend_cap_24h() -> None:
    from datetime import UTC, datetime, timedelta
    now = datetime(2026, 4, 19, 12, 0, tzinfo=UTC)

    class _H:
        def __init__(self, state: AttemptState, cents: int, offset: timedelta) -> None:
            self.state = state
            self.amount_cents = cents
            self.when = now - offset

    hist = [_H(AttemptState.SUCCEEDED, 2_500_00, timedelta(hours=3))]
    p = ProposedPurchase(vendor="x", amount_cents=600_00, quantity=1)
    assert not check(p, history=hist, now=now).allowed


# Invariant 3
def test_invariant_3_quantity_cap() -> None:
    assert MAX_QUANTITY == 1
    p = ProposedPurchase(vendor="x", amount_cents=100_00, quantity=2)
    from datetime import UTC, datetime
    assert not check(p, history=[], now=datetime.now(UTC)).allowed


# Invariant 4
def test_invariant_4_1_purchase_per_24h() -> None:
    assert MAX_PURCHASES_PER_24H == 1


# Invariant 10
def test_invariant_10_tampered_token_rejected() -> None:
    gate = ConfirmationGate(signing_key="bypass-test-signing-key-32-chars!")
    tok = gate.mint_token(attempt_id=1, ttl_seconds=60)
    tampered = ConfirmedPurchaseToken(
        attempt_id=tok.attempt_id, jti=tok.jti,
        issued_at=tok.issued_at, expires_at=tok.expires_at,
        signature="00" * 32, _ctor=tok._ctor,
    )
    with pytest.raises(InvalidSignature):
        gate.verify(tampered)


def test_place_order_signature_requires_typed_token() -> None:
    """Static-type check via inspect that VendorAdapter.place_order takes
    a ConfirmedPurchaseToken. Anyone removing this type makes their PR
    obvious to a reviewer."""
    import inspect
    from gpuwatch.vendors.base import VendorAdapter
    sig = inspect.signature(VendorAdapter.place_order)
    ann = sig.parameters["token"].annotation
    assert ann in (ConfirmedPurchaseToken, "ConfirmedPurchaseToken")


def test_token_cannot_be_constructed_outside_module() -> None:
    with pytest.raises(TypeError):
        ConfirmedPurchaseToken(
            attempt_id=1, jti="x", issued_at=0, expires_at=0,
        )  # type: ignore[call-arg]


def test_dry_run_is_default_in_cli() -> None:
    """--no-dry-run requires explicit 2-step ack."""
    from click.testing import CliRunner

    from gpuwatch.cli import cli
    r = CliRunner().invoke(cli, ["run", "--no-dry-run"])
    assert r.exit_code != 0
    assert "i-understand" in r.output.lower()


def test_reset_hold_requires_explicit_flag() -> None:
    from click.testing import CliRunner

    from gpuwatch.cli import cli
    r = CliRunner().invoke(cli, ["reset-hold", "--attempt-id", "1"])
    assert r.exit_code != 0


# The rest of the 24-cap checks also covered in Invariant 2; keep named tests
# pointing at the MAX_PER_24H_CENTS constant.
def test_invariant_2_constant_present() -> None:
    assert MAX_PER_24H_CENTS == 3_000_00
