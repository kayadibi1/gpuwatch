"""Confirmation coordinator: orchestrate mint -> prompt -> wait -> verify.

Usage in Phase 4 checkout flow:

    outcome, token = await coord.prompt_and_wait(
        attempt_id=42, caption="Ready to place order? ...", ttl_seconds=120,
        photo=screenshot_path,
    )
    if outcome is ConfirmationOutcome.CONFIRMED:
        await adapter.place_order(token)
    else:
        abandon(...)

The coordinator holds a map of pending jtis -> asyncio.Future so that the
telegram bot's callback handler can `submit_callback(jti, decision)` to
deliver the user's choice. Unknown jtis are silently dropped.
"""
from __future__ import annotations

import asyncio
from enum import StrEnum
from pathlib import Path
from typing import Protocol

import structlog

from gpuwatch.core.confirmation import (
    ConfirmationError,
    ConfirmationGate,
)
from gpuwatch.core.tokens import ConfirmedPurchaseToken

log = structlog.get_logger(__name__)


class ConfirmationOutcome(StrEnum):
    CONFIRMED = "confirmed"
    CANCELLED = "cancelled"
    TIMEOUT = "timeout"
    EXPIRED = "expired"


class _RouterLike(Protocol):
    async def send(self, req) -> bool: ...  # NotificationRequest


class ConfirmationCoordinator:
    def __init__(self, *, gate: ConfirmationGate, router: _RouterLike) -> None:
        self._gate = gate
        self._router = router
        self._pending: dict[str, asyncio.Future[str]] = {}

    def _pending_jtis(self) -> list[str]:
        return list(self._pending.keys())

    async def prompt_and_wait(
        self,
        *,
        attempt_id: int,
        caption: str,
        ttl_seconds: float = 120,
        photo: Path | None = None,
    ) -> tuple[ConfirmationOutcome, ConfirmedPurchaseToken | None]:
        token = self._gate.mint_token(attempt_id=attempt_id, ttl_seconds=int(ttl_seconds))
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[str] = loop.create_future()
        self._pending[token.jti] = fut

        from gpuwatch.notify.router import NotificationRequest  # avoid cycle
        await self._router.send(
            NotificationRequest(
                kind="confirm_required",
                dedup_key=f"attempt-{attempt_id}",
                text=caption,
                email_subject="gpuwatch: confirm purchase",
                photo=photo,
                confirmation_jti=token.jti,
                bypass_dedup=True,
            )
        )

        try:
            decision = await asyncio.wait_for(fut, timeout=ttl_seconds)
        except asyncio.TimeoutError:
            self._pending.pop(token.jti, None)
            return ConfirmationOutcome.TIMEOUT, None
        finally:
            self._pending.pop(token.jti, None)

        if decision == "cancel":
            return ConfirmationOutcome.CANCELLED, None
        # Decision == "confirm": verify and consume.
        try:
            self._gate.verify(token)
        except ConfirmationError as exc:
            log.warning("coord.verify_failed", attempt_id=attempt_id, error=str(exc))
            return ConfirmationOutcome.EXPIRED, None
        self._gate.consume(token)
        return ConfirmationOutcome.CONFIRMED, token

    def submit_callback(self, *, jti: str, decision: str) -> None:
        fut = self._pending.get(jti)
        if fut is None or fut.done():
            return
        fut.set_result(decision)
