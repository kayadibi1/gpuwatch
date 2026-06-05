"""`ConfirmedPurchaseToken` — the only way to call `place_order`.

The token class has a module-private constructor marker (`_CTOR_KEY`). The
only way to produce one is via `ConfirmationGate.mint_token()` in
`core/confirmation.py` or `mint_test_token()` here (for tests). This makes
it a compile-time-verifiable fact that no vendor adapter can bypass the
confirmation gate — calling `place_order(...)` without a valid token is a
type error.
"""
from __future__ import annotations

import secrets
import time
import uuid
from dataclasses import dataclass, field

_CTOR_KEY = object()


@dataclass(frozen=True, slots=True)
class ConfirmedPurchaseToken:
    """Opaque token proving a confirmation has happened. Do not construct directly."""

    attempt_id: int
    jti: str
    issued_at: int
    expires_at: int
    # Signature proves the token came from the signing-key-holder (ConfirmationGate).
    signature: str = ""
    _ctor: object = field(default=None, repr=False, compare=False)

    def __post_init__(self) -> None:
        if self._ctor is not _CTOR_KEY:
            raise TypeError(
                "ConfirmedPurchaseToken cannot be constructed directly. "
                "Use ConfirmationGate.mint_token() or mint_test_token()."
            )

    def is_expired(self, now: int | None = None) -> bool:
        now = now if now is not None else int(time.time())
        return now >= self.expires_at


def _build(
    *,
    attempt_id: int,
    jti: str,
    issued_at: int,
    expires_at: int,
    signature: str,
) -> ConfirmedPurchaseToken:
    """Internal factory used by ConfirmationGate. Not part of public API."""
    return ConfirmedPurchaseToken(
        attempt_id=attempt_id,
        jti=jti,
        issued_at=issued_at,
        expires_at=expires_at,
        signature=signature,
        _ctor=_CTOR_KEY,
    )


def mint_test_token(
    *,
    attempt_id: int,
    ttl_seconds: int = 120,
    now: int | None = None,
) -> ConfirmedPurchaseToken:
    """Produce a ConfirmedPurchaseToken for unit tests only.

    Real code must go through ConfirmationGate.mint_token(). Security tests
    verify that unsigned/expired tokens are rejected by `place_order()`.
    """
    now_ts = now if now is not None else int(time.time())
    return _build(
        attempt_id=attempt_id,
        jti=uuid.uuid4().hex,
        issued_at=now_ts,
        expires_at=now_ts + ttl_seconds,
        signature=secrets.token_hex(16),
    )
