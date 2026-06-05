"""Signed 120s-TTL confirmation tokens.

ConfirmationGate is the only module allowed to mint ConfirmedPurchaseToken
instances for production code. The signing key comes from the keyring
(SecretKey.CONFIRMATION_SIGNING_KEY) and is passed in at construction.

Design:
- The token is an HMAC-signed JWT-like blob (HS256) carrying
  {attempt_id, jti, iat, exp}.
- `mint_token()` returns a ConfirmedPurchaseToken with the signature.
- `serialize()` produces a compact string safe to put in Telegram
  callback_data (<= 64 bytes required by Telegram).
- `deserialize()` + `verify()` split the checks: deserialize validates the
  signature, verify checks expiry + replay.
- A process-local set of consumed JTIs prevents replay within a single
  process lifetime; the `confirmation_tokens` DB table will provide
  cross-restart protection in Task 9.
"""
from __future__ import annotations

import hmac
import json
import time
import uuid
from base64 import urlsafe_b64decode, urlsafe_b64encode
from dataclasses import dataclass
from hashlib import sha256

from gpuwatch.core.tokens import ConfirmedPurchaseToken, _build


class ConfirmationError(Exception):
    """Base for all confirmation-gate errors."""


class InvalidSignature(ConfirmationError):
    """Token signature does not match the signing key."""


class TokenExpired(ConfirmationError):
    """Token expired."""


class TokenAlreadyUsed(ConfirmationError):
    """Token was already consumed (replay attempt)."""


@dataclass(frozen=True, slots=True)
class TokenPayload:
    attempt_id: int
    jti: str
    issued_at: int
    expires_at: int


class ConfirmationGate:
    """Mints, serializes, and verifies ConfirmedPurchaseToken instances.

    Not thread-safe for the consumed-JTI set; caller should serialize calls.
    """

    def __init__(self, signing_key: str) -> None:
        if len(signing_key) < 32:
            raise ValueError("signing_key must be >= 32 chars")
        self._key = signing_key.encode("utf-8")
        self._consumed: set[str] = set()

    def mint_token(
        self,
        attempt_id: int,
        ttl_seconds: int = 120,
        *,
        now: int | None = None,
    ) -> ConfirmedPurchaseToken:
        now_ts = now if now is not None else int(time.time())
        jti = uuid.uuid4().hex
        exp = now_ts + ttl_seconds
        sig = self._sign(attempt_id, jti, now_ts, exp)
        return _build(
            attempt_id=attempt_id,
            jti=jti,
            issued_at=now_ts,
            expires_at=exp,
            signature=sig,
        )

    def verify(
        self,
        token: ConfirmedPurchaseToken,
        *,
        now: int | None = None,
    ) -> TokenPayload:
        expected = self._sign(
            token.attempt_id, token.jti, token.issued_at, token.expires_at
        )
        if not hmac.compare_digest(expected, token.signature):
            raise InvalidSignature("token signature mismatch")
        if token.jti in self._consumed:
            raise TokenAlreadyUsed(f"token {token.jti} already consumed")
        now_ts = now if now is not None else int(time.time())
        if now_ts >= token.expires_at:
            raise TokenExpired(f"token expired at {token.expires_at}")
        return TokenPayload(
            attempt_id=token.attempt_id,
            jti=token.jti,
            issued_at=token.issued_at,
            expires_at=token.expires_at,
        )

    def consume(self, token: ConfirmedPurchaseToken) -> None:
        """Mark token as consumed. Future verify() calls will raise TokenAlreadyUsed."""
        self._consumed.add(token.jti)

    def serialize(self, token: ConfirmedPurchaseToken) -> str:
        """Produce a compact string for Telegram callback_data."""
        payload = {
            "a": token.attempt_id,
            "j": token.jti,
            "i": token.issued_at,
            "e": token.expires_at,
        }
        payload_b = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        sig_b = bytes.fromhex(token.signature)
        return (
            urlsafe_b64encode(payload_b).rstrip(b"=").decode("ascii")
            + "."
            + urlsafe_b64encode(sig_b).rstrip(b"=").decode("ascii")
        )

    def deserialize(self, blob: str) -> ConfirmedPurchaseToken:
        try:
            payload_part, sig_part = blob.split(".", 1)
            pad = "=" * (-len(payload_part) % 4)
            payload = json.loads(urlsafe_b64decode(payload_part + pad))
            sig_pad = "=" * (-len(sig_part) % 4)
            sig_bytes = urlsafe_b64decode(sig_part + sig_pad)
        except (ValueError, json.JSONDecodeError) as exc:
            raise InvalidSignature(f"malformed token blob: {exc}") from exc
        sig_hex = sig_bytes.hex()
        try:
            token = _build(
                attempt_id=int(payload["a"]),
                jti=str(payload["j"]),
                issued_at=int(payload["i"]),
                expires_at=int(payload["e"]),
                signature=sig_hex,
            )
        except (KeyError, TypeError) as exc:
            raise InvalidSignature(f"missing field: {exc}") from exc
        expected = self._sign(
            token.attempt_id, token.jti, token.issued_at, token.expires_at
        )
        if not hmac.compare_digest(expected, token.signature):
            raise InvalidSignature("signature mismatch on deserialize")
        return token

    def _sign(self, attempt_id: int, jti: str, iat: int, exp: int) -> str:
        msg = f"{attempt_id}|{jti}|{iat}|{exp}".encode("utf-8")
        return hmac.new(self._key, msg, sha256).hexdigest()
