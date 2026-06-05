"""Shared enums and constants for core safety-critical modules."""
from __future__ import annotations

from enum import StrEnum


class Condition(StrEnum):
    """Verified condition of a listing. Only NEW_FIRST_PARTY can be purchased."""

    NEW_FIRST_PARTY = "new_first_party"
    OPEN_BOX = "open_box"
    REFURBISHED = "refurbished"
    USED = "used"
    MARKETPLACE = "marketplace"          # new but third-party sold
    UNKNOWN = "unknown"                   # fail-closed default


class AttemptState(StrEnum):
    """Purchase-attempt state. See spec §7 state machine."""

    ATTEMPTING = "attempting"
    IN_CART = "in_cart"
    AWAITING_CONFIRMATION = "awaiting_confirmation"
    CONFIRMED = "confirmed"
    PLACED = "placed"
    SUCCEEDED = "succeeded"
    UNKNOWN = "unknown"                   # post-click uncertainty; MANUAL RESET
    ABANDONED = "abandoned"
    FAILED = "failed"


# States that count toward the 24h purchase cap.
COUNTS_TOWARD_CAP: frozenset[AttemptState] = frozenset(
    {
        AttemptState.CONFIRMED,
        AttemptState.PLACED,
        AttemptState.SUCCEEDED,
        AttemptState.UNKNOWN,
    }
)

# States that indicate an attempt is actively in flight (mutex held).
IN_FLIGHT: frozenset[AttemptState] = frozenset(
    {
        AttemptState.ATTEMPTING,
        AttemptState.IN_CART,
        AttemptState.AWAITING_CONFIRMATION,
        AttemptState.CONFIRMED,
        AttemptState.PLACED,
    }
)
