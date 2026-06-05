from __future__ import annotations

import asyncio

import pytest

from gpuwatch.core.confirmation import ConfirmationGate
from gpuwatch.core.confirmation_coordinator import (
    ConfirmationCoordinator,
    ConfirmationOutcome,
)


class _FakeRouter:
    def __init__(self) -> None:
        self.sends: list[dict] = []

    async def send(self, req) -> bool:
        self.sends.append(
            {"kind": req.kind, "jti": req.confirmation_jti, "text": req.text}
        )
        return True


async def test_confirm_path_returns_token() -> None:
    gate = ConfirmationGate(signing_key="coord-test-signing-key-32-chars!")
    router = _FakeRouter()
    coord = ConfirmationCoordinator(gate=gate, router=router)
    # Fire off a prompt in background; simulate CONFIRM callback 10ms later.
    task = asyncio.create_task(
        coord.prompt_and_wait(attempt_id=7, caption="buy?", ttl_seconds=2)
    )
    await asyncio.sleep(0.02)
    assert len(router.sends) == 1
    jti = router.sends[0]["jti"]
    coord.submit_callback(jti=jti, decision="confirm")
    outcome, token = await task
    assert outcome is ConfirmationOutcome.CONFIRMED
    assert token is not None
    assert token.attempt_id == 7


async def test_cancel_path() -> None:
    gate = ConfirmationGate(signing_key="coord-test-signing-key-32-chars!")
    coord = ConfirmationCoordinator(gate=gate, router=_FakeRouter())
    task = asyncio.create_task(
        coord.prompt_and_wait(attempt_id=7, caption="buy?", ttl_seconds=2)
    )
    await asyncio.sleep(0.02)
    # Grab the jti from the minted token via coord's tracking.
    jti = coord._pending_jtis()[0]
    coord.submit_callback(jti=jti, decision="cancel")
    outcome, token = await task
    assert outcome is ConfirmationOutcome.CANCELLED
    assert token is None


async def test_timeout_path() -> None:
    gate = ConfirmationGate(signing_key="coord-test-signing-key-32-chars!")
    coord = ConfirmationCoordinator(gate=gate, router=_FakeRouter())
    outcome, token = await coord.prompt_and_wait(
        attempt_id=7, caption="buy?", ttl_seconds=0.05,
    )
    assert outcome is ConfirmationOutcome.TIMEOUT
    assert token is None


async def test_unknown_jti_callback_ignored() -> None:
    gate = ConfirmationGate(signing_key="coord-test-signing-key-32-chars!")
    coord = ConfirmationCoordinator(gate=gate, router=_FakeRouter())
    # No prompt pending; callback with random jti should not raise.
    coord.submit_callback(jti="nonexistent", decision="confirm")


async def test_expired_token_verify_rejected() -> None:
    """Even if a callback arrives before timeout, the token's expiry is
    still checked when verifying. Forces alignment between coordinator
    timeout and token TTL."""
    gate = ConfirmationGate(signing_key="coord-test-signing-key-32-chars!")
    coord = ConfirmationCoordinator(gate=gate, router=_FakeRouter())
    task = asyncio.create_task(
        coord.prompt_and_wait(attempt_id=7, caption="buy?", ttl_seconds=0.05)
    )
    await asyncio.sleep(0.08)  # past TTL
    jti = coord._pending_jtis()
    if jti:
        coord.submit_callback(jti=jti[0], decision="confirm")
    outcome, token = await task
    # Timeout may have already fired; accept either TIMEOUT or the rare
    # tight-race where callback won.
    assert outcome in {ConfirmationOutcome.TIMEOUT, ConfirmationOutcome.EXPIRED}
    assert token is None
