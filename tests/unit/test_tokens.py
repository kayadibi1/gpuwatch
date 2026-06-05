from __future__ import annotations

import pytest

from gpuwatch.core.tokens import ConfirmedPurchaseToken, mint_test_token


def test_cannot_construct_directly() -> None:
    with pytest.raises(TypeError):
        ConfirmedPurchaseToken(attempt_id=1, jti="x", issued_at=0, expires_at=0)  # type: ignore[call-arg]


def test_mint_test_token_works_only_in_tests() -> None:
    t = mint_test_token(attempt_id=42)
    assert t.attempt_id == 42
    assert t.jti


def test_token_expiry_check() -> None:
    t = mint_test_token(attempt_id=1, ttl_seconds=-1)
    assert t.is_expired()
    t2 = mint_test_token(attempt_id=1, ttl_seconds=60)
    assert not t2.is_expired()
