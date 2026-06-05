from __future__ import annotations

import time

import pytest

from gpuwatch.core.confirmation import (
    ConfirmationGate,
    InvalidSignature,
    TokenExpired,
    TokenAlreadyUsed,
)


def test_mint_then_verify_roundtrip() -> None:
    gate = ConfirmationGate(signing_key="test-signing-key-32-bytes-long!!!")
    tok = gate.mint_token(attempt_id=7, ttl_seconds=60)
    assert tok.attempt_id == 7
    payload = gate.verify(tok)
    assert payload.attempt_id == 7


def test_verify_rejects_tampered_signature() -> None:
    gate = ConfirmationGate(signing_key="test-signing-key-32-bytes-long!!!")
    tok = gate.mint_token(attempt_id=7, ttl_seconds=60)
    tampered = tok.__class__(
        attempt_id=tok.attempt_id,
        jti=tok.jti,
        issued_at=tok.issued_at,
        expires_at=tok.expires_at,
        signature="00" * 32,  # swapped
        _ctor=tok._ctor,
    )
    with pytest.raises(InvalidSignature):
        gate.verify(tampered)


def test_verify_rejects_expired_token() -> None:
    gate = ConfirmationGate(signing_key="test-signing-key-32-bytes-long!!!")
    tok = gate.mint_token(attempt_id=7, ttl_seconds=1, now=int(time.time()) - 10)
    with pytest.raises(TokenExpired):
        gate.verify(tok)


def test_verify_rejects_replay_after_consume() -> None:
    gate = ConfirmationGate(signing_key="test-signing-key-32-bytes-long!!!")
    tok = gate.mint_token(attempt_id=7, ttl_seconds=60)
    gate.consume(tok)
    with pytest.raises(TokenAlreadyUsed):
        gate.verify(tok)


def test_signed_blob_roundtrip_via_callback_data() -> None:
    """Simulates the Telegram callback_data round-trip: mint -> serialize ->
    deserialize -> verify."""
    gate = ConfirmationGate(signing_key="test-signing-key-32-bytes-long!!!")
    tok = gate.mint_token(attempt_id=7, ttl_seconds=60)
    blob = gate.serialize(tok)
    assert isinstance(blob, str)
    tok2 = gate.deserialize(blob)
    payload = gate.verify(tok2)
    assert payload.attempt_id == 7


def test_deserialize_rejects_invalid_blob() -> None:
    gate = ConfirmationGate(signing_key="test-signing-key-32-bytes-long!!!")
    with pytest.raises(InvalidSignature):
        gate.deserialize("not.a.valid.jwt")
