"""Checkout orchestrator - the one place that walks the full state machine.

Entry: `run(listing_id, expected_total_cents, product_url)` returns a
structured outcome and the attempt_id for downstream code.

State machine (each transition committed to DB BEFORE the next action):

    ATTEMPTING (insert)
        -> IN_CART                 after add_to_cart
        -> AWAITING_CONFIRMATION   after pre-click verify + screenshot
        -> CONFIRMED               after user clicks CONFIRM
        -> PLACED                  BEFORE clicking place_order
        -> SUCCEEDED               confirmation # parsed
        -> UNKNOWN                 post-click exception or unparseable response
        -> ABANDONED               any pre-click failure, timeout, cancel, or dry-run
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path

import structlog

from gpuwatch.core.checkout_lock import CheckoutLock, CheckoutLockBusy
from gpuwatch.core.confirmation_coordinator import (
    ConfirmationCoordinator,
    ConfirmationOutcome,
)
from gpuwatch.core.guardrails import (
    MAX_PER_TX_CENTS,
    GuardrailDecision,
    ProposedPurchase,
)
from gpuwatch.core.guardrails import check as guardrail_check
from gpuwatch.core.pre_click_verifier import (
    ExpectedPayment,
    ExpectedShipTo,
    PreClickVerifier,
    ReviewPageData,
)
from gpuwatch.core.screenshot import ScreenshotFailure, capture_with_precondition
from gpuwatch.core.types import AttemptState
from gpuwatch.state.models import PurchaseAttempt
from gpuwatch.state.repo import Repo
from gpuwatch.vendors.base import CheckoutResult, VendorAdapter

log = structlog.get_logger(__name__)


class OrchestratorOutcome(StrEnum):
    SUCCEEDED = "succeeded"
    UNKNOWN_POST_CLICK = "unknown_post_click"
    USER_CANCELLED = "user_cancelled"
    CONFIRMATION_TIMEOUT = "confirmation_timeout"
    PRE_CLICK_REJECTED = "pre_click_rejected"
    SCREENSHOT_FAILED = "screenshot_failed"
    GUARDRAIL_REJECTED = "guardrail_rejected"
    LOCK_BUSY = "lock_busy"
    ADD_TO_CART_FAILED = "add_to_cart_failed"
    DRY_RUN = "dry_run"


@dataclass(frozen=True, slots=True)
class RunResult:
    outcome: OrchestratorOutcome
    attempt_id: int
    reason: str = ""
    order_number: str | None = None


@dataclass(frozen=True, slots=True)
class CheckoutConfig:
    payment: ExpectedPayment
    ship_to: ExpectedShipTo
    screenshots_dir: Path
    full_auto_after_first: bool = False
    dry_run: bool = True
    lock_timeout_seconds: float = 30.0
    confirmation_ttl_seconds: int = 120


@dataclass(frozen=True, slots=True)
class _HistoryProxy:
    state: AttemptState
    amount_cents: int
    when: datetime


class CheckoutOrchestrator:
    def __init__(
        self,
        *,
        repo: Repo,
        coordinator: ConfirmationCoordinator,
        checkout_lock: CheckoutLock,
        config: CheckoutConfig,
        adapter: VendorAdapter | None = None,
    ) -> None:
        self._repo = repo
        self._coord = coordinator
        self._lock = checkout_lock
        self._config = config
        self._verifier = PreClickVerifier()
        # For testability: callers can provide a factory that maps url->adapter,
        # otherwise a single adapter is used.
        self._adapter = adapter
        self._adapter_factory = None

    def set_adapter_factory(self, factory) -> None:
        self._adapter_factory = factory

    def _get_adapter(self, url: str) -> VendorAdapter:
        if self._adapter_factory is not None:
            return self._adapter_factory(url)
        if self._adapter is None:
            raise RuntimeError("orchestrator has neither adapter nor adapter_factory")
        return self._adapter

    async def run(
        self,
        *,
        listing_id: int,
        expected_total_cents: int,
        product_url: str,
    ) -> RunResult:
        listing = self._repo.get_listing(listing_id)
        if listing is None:
            raise ValueError(f"listing {listing_id} not found")

        # Invariants 1-5: guardrails (hard-coded caps).
        now = datetime.now(UTC)
        history = self._repo.purchase_history_window(window_hours=48, now=now)
        hist_items = [
            _HistoryProxy(
                h.state,
                h.expected_total or 0,
                h.started_at if h.started_at.tzinfo is not None
                else h.started_at.replace(tzinfo=UTC),
            )
            for h in history
        ]
        decision: GuardrailDecision = guardrail_check(
            ProposedPurchase(
                vendor=listing.vendor, amount_cents=expected_total_cents, quantity=1,
            ),
            history=hist_items,
            now=now,
        )

        # Insert attempt (ATTEMPTING) FIRST so post-click crash recovery has a row.
        attempt_id = self._repo.insert_attempt(PurchaseAttempt(
            listing_id=listing_id, vendor=listing.vendor, state=AttemptState.ATTEMPTING,
            started_at=now, last_state_at=now,
            expected_total=expected_total_cents, quantity=1,
        ))

        if not decision.allowed:
            self._abandon(attempt_id, reason=f"guardrail: {decision.reason}")
            return RunResult(
                outcome=OrchestratorOutcome.GUARDRAIL_REJECTED,
                attempt_id=attempt_id, reason=decision.reason,
            )

        # Invariant 5: global checkout mutex.
        try:
            async with self._lock.acquire(
                vendor=listing.vendor, timeout=self._config.lock_timeout_seconds,
            ):
                return await self._inside_lock(
                    attempt_id=attempt_id, listing_vendor=listing.vendor,
                    product_url=product_url,
                    expected_total_cents=expected_total_cents,
                )
        except CheckoutLockBusy:
            self._abandon(attempt_id, reason="lock busy")
            return RunResult(
                outcome=OrchestratorOutcome.LOCK_BUSY,
                attempt_id=attempt_id, reason="another checkout in flight",
            )

    async def _inside_lock(
        self,
        *,
        attempt_id: int,
        listing_vendor: str,
        product_url: str,
        expected_total_cents: int,
    ) -> RunResult:
        adapter = self._get_adapter(product_url)

        # Cart add.
        try:
            await adapter.add_to_cart(product_url)
        except Exception as exc:  # noqa: BLE001
            log.warning("orch.add_to_cart_failed", attempt_id=attempt_id, error=str(exc))
            self._abandon(attempt_id, reason=f"add_to_cart failed: {exc}")
            return RunResult(
                outcome=OrchestratorOutcome.ADD_TO_CART_FAILED,
                attempt_id=attempt_id, reason=str(exc),
            )
        self._repo.update_attempt_state(attempt_id, AttemptState.IN_CART)

        # Review page parse.
        try:
            raw = await adapter.proceed_to_review()
        except Exception as exc:  # noqa: BLE001
            self._abandon(attempt_id, reason=f"review parse failed: {exc}")
            return RunResult(
                outcome=OrchestratorOutcome.ADD_TO_CART_FAILED,
                attempt_id=attempt_id, reason=str(exc),
            )
        try:
            review = ReviewPageData.model_validate(raw)
        except Exception as exc:  # noqa: BLE001
            self._abandon(attempt_id, reason=f"review data invalid: {exc}")
            return RunResult(
                outcome=OrchestratorOutcome.PRE_CLICK_REJECTED,
                attempt_id=attempt_id, reason=str(exc),
            )

        # Pre-click verify (invariants 6-8 + quantity + price cap).
        pre = self._verifier.verify(
            payment=self._config.payment,
            ship_to=self._config.ship_to,
            review=review,
        )
        if not pre.passed:
            # Record audit trail of what we saw.
            self._repo.update_attempt_state(
                attempt_id, AttemptState.ABANDONED,
                failure_reason=f"pre-click: {pre.reason}",
                final_total=review.total_cents,
                card_last4=review.card_last4,
                card_exp_month=review.card_exp_month,
                card_exp_year=review.card_exp_year,
                card_brand=review.card_brand,
                ship_name=review.ship_name,
                ship_street_number=review.ship_street_number,
                ship_zip=review.ship_zip,
            )
            return RunResult(
                outcome=OrchestratorOutcome.PRE_CLICK_REJECTED,
                attempt_id=attempt_id, reason=pre.reason,
            )

        # Screenshot (invariant 9).
        screenshot_path = (
            self._config.screenshots_dir
            / f"{listing_vendor}-{attempt_id}-{uuid.uuid4().hex[:8]}.png"
        )
        page = getattr(adapter, "page", None)
        if page is None:
            # For vendors that don't expose .page, skip precondition (phase-4 stubs).
            # Tests inject a page; production adapters will override.
            self._abandon(attempt_id, reason="adapter has no page() for screenshot")
            return RunResult(
                outcome=OrchestratorOutcome.SCREENSHOT_FAILED, attempt_id=attempt_id,
                reason="adapter has no page()",
            )
        try:
            await capture_with_precondition(
                page(), screenshot_path, vendor=listing_vendor, attempt_id=attempt_id,
            )
        except ScreenshotFailure as exc:
            self._abandon(attempt_id, reason=f"screenshot: {exc}")
            return RunResult(
                outcome=OrchestratorOutcome.SCREENSHOT_FAILED,
                attempt_id=attempt_id, reason=str(exc),
            )

        self._repo.update_attempt_state(
            attempt_id, AttemptState.AWAITING_CONFIRMATION,
            final_total=review.total_cents,
            card_last4=review.card_last4,
            card_exp_month=review.card_exp_month,
            card_exp_year=review.card_exp_year,
            card_brand=review.card_brand,
            ship_name=review.ship_name,
            ship_street_number=review.ship_street_number,
            ship_zip=review.ship_zip,
            screenshot_path=str(screenshot_path),
        )

        # Confirmation gate (invariant 10).
        caption = (
            f"gpuwatch: ready to place order ({listing_vendor})\n"
            f"Total: ${review.total_cents/100:.2f}\n"
            f"Card ending {review.card_last4} / ship to ZIP {review.ship_zip}\n"
            "CONFIRM within 120s to buy."
        )
        outcome, token = await self._coord.prompt_and_wait(
            attempt_id=attempt_id, caption=caption,
            ttl_seconds=self._config.confirmation_ttl_seconds,
            photo=screenshot_path,
        )

        if outcome is ConfirmationOutcome.TIMEOUT:
            self._abandon(attempt_id, reason="confirmation timeout")
            return RunResult(
                outcome=OrchestratorOutcome.CONFIRMATION_TIMEOUT,
                attempt_id=attempt_id, reason="timeout",
            )
        if outcome is ConfirmationOutcome.CANCELLED:
            self._abandon(attempt_id, reason="user cancelled")
            return RunResult(
                outcome=OrchestratorOutcome.USER_CANCELLED,
                attempt_id=attempt_id, reason="user cancelled",
            )
        if outcome is not ConfirmationOutcome.CONFIRMED or token is None:
            self._abandon(attempt_id, reason=f"confirmation: {outcome}")
            return RunResult(
                outcome=OrchestratorOutcome.CONFIRMATION_TIMEOUT,
                attempt_id=attempt_id, reason=str(outcome),
            )

        # Mark CONFIRMED.
        self._repo.update_attempt_state(attempt_id, AttemptState.CONFIRMED)

        # Dry-run off-ramp - do NOT click.
        if self._config.dry_run:
            self._abandon(attempt_id, reason="dry-run")
            return RunResult(
                outcome=OrchestratorOutcome.DRY_RUN,
                attempt_id=attempt_id, reason="dry-run",
            )

        # Final price re-check (invariant 1, final-millisecond).
        if review.total_cents > MAX_PER_TX_CENTS:
            self._abandon(attempt_id, reason="price re-check failed")
            return RunResult(
                outcome=OrchestratorOutcome.PRE_CLICK_REJECTED,
                attempt_id=attempt_id, reason="price cap at final check",
            )

        # Mark PLACED before the click - the "pessimistic two-phase" record.
        self._repo.update_attempt_state(attempt_id, AttemptState.PLACED)

        # Click.
        try:
            result: CheckoutResult = await adapter.place_order(token)
        except Exception as exc:  # noqa: BLE001
            log.warning("orch.place_order_error", attempt_id=attempt_id, error=str(exc))
            self._repo.update_attempt_state(
                attempt_id, AttemptState.UNKNOWN,
                failure_reason=f"post-click exception: {exc}",
            )
            return RunResult(
                outcome=OrchestratorOutcome.UNKNOWN_POST_CLICK,
                attempt_id=attempt_id, reason=str(exc),
            )

        if result.success and result.order_number:
            self._repo.update_attempt_state(
                attempt_id, AttemptState.SUCCEEDED,
                order_number=result.order_number,
            )
            return RunResult(
                outcome=OrchestratorOutcome.SUCCEEDED,
                attempt_id=attempt_id, order_number=result.order_number,
            )

        # Post-click but no parseable confirm # -> UNKNOWN (manual check required).
        self._repo.update_attempt_state(
            attempt_id, AttemptState.UNKNOWN,
            failure_reason=result.failure_reason or "no order number parsed",
        )
        return RunResult(
            outcome=OrchestratorOutcome.UNKNOWN_POST_CLICK,
            attempt_id=attempt_id, reason=result.failure_reason or "no order number",
        )

    def _abandon(self, attempt_id: int, *, reason: str) -> None:
        self._repo.update_attempt_state(
            attempt_id, AttemptState.ABANDONED, failure_reason=reason,
        )
