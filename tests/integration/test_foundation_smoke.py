"""End-to-end smoke test for Phase 1: does every module import cleanly and
compose correctly? Proves no circular imports and that the public API
surface works as documented in the spec."""
from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from gpuwatch.core.checkout_lock import CheckoutLock
from gpuwatch.core.condition_verifier import ConditionSignals, ConditionVerifier
from gpuwatch.core.confirmation import ConfirmationGate
from gpuwatch.core.guardrails import ProposedPurchase, check
from gpuwatch.core.logging import configure_logging
from gpuwatch.core.types import AttemptState, Condition
from gpuwatch.state.db import open_db
from gpuwatch.state.models import Listing, PurchaseAttempt
from gpuwatch.state.repo import Repo
from gpuwatch.vendors.base import VendorAdapter
from gpuwatch.vendors.registry import list_adapters, reset_registry


pytestmark = pytest.mark.integration


def test_end_to_end_foundation(tmp_path: Path) -> None:
    configure_logging(level="WARNING", logs_dir=tmp_path / "logs")

    engine = open_db(tmp_path / "g.db", passphrase=None)
    repo = Repo(engine)

    now = datetime.now(UTC)
    listing = Listing(
        vendor="bestbuy", vendor_sku="BB-1",
        url="https://www.bestbuy.com/site/x.p",
        title="NVIDIA GeForce RTX 5090 FE",
        brand="FE", model="FE", match_tier=1,
        first_seen=now, last_seen=now,
    )
    listing_id = repo.upsert_listing(listing)

    verifier = ConditionVerifier()
    sig = ConditionSignals(
        vendor="bestbuy",
        url=listing.url,
        page_text=listing.title,
        breadcrumb_text="Graphics Cards",
        jsonld_condition="https://schema.org/NewCondition",
        sold_by="Best Buy",
        ships_from="Best Buy",
    )
    vres = verifier.verify(sig)
    assert vres.passed and vres.condition is Condition.NEW_FIRST_PARTY

    gate = ConfirmationGate(signing_key="integration-test-signing-key-xxxx")
    proposed = ProposedPurchase(vendor="bestbuy", amount_cents=1_999_00, quantity=1)
    guard = check(proposed, history=[], now=now)
    assert guard.allowed

    lock = CheckoutLock()
    assert lock.current_holder() is None

    attempt_id = repo.insert_attempt(
        PurchaseAttempt(
            listing_id=listing_id, vendor="bestbuy",
            state=AttemptState.ATTEMPTING,
            started_at=now, last_state_at=now,
            expected_total=proposed.amount_cents, quantity=1,
        )
    )
    token = gate.mint_token(attempt_id=attempt_id, ttl_seconds=30)
    payload = gate.verify(token)
    assert payload.attempt_id == attempt_id

    reset_registry()
    assert list_adapters() == []

    # If we got here with no exceptions, Phase 1 composes.
    assert issubclass(VendorAdapter, object)
