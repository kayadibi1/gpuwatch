"""Vendor adapter abstract base class.

All vendor-specific code lives behind this interface. The scheduler and
checkout orchestrator only ever see `VendorAdapter` instances — they do
not reach inside.

Key signature: `place_order(token: ConfirmedPurchaseToken)`. This is the
type-level enforcement of invariant 10 — you cannot call place_order
without going through the ConfirmationGate first.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

from gpuwatch.core.tokens import ConfirmedPurchaseToken


@dataclass(frozen=True, slots=True)
class CheckResult:
    """One candidate listing returned by check_stock()."""

    vendor_sku: str
    url: str
    title: str
    brand: str | None
    model: str | None
    price_cents: int | None
    in_stock: bool
    # Raw signals for the ConditionVerifier (populated by the adapter from
    # the page it fetched).
    signals: dict[str, object]


@dataclass(frozen=True, slots=True)
class CheckoutResult:
    success: bool
    order_number: str | None = None
    failure_reason: str | None = None
    screenshot_path: str | None = None


class VendorAdapter(ABC):
    """Abstract interface. Subclasses set `name` and implement each method."""

    name: str = ""

    @abstractmethod
    async def check_stock(self) -> list[CheckResult]:
        """Return candidate listings. Empty list means nothing to look at."""

    @abstractmethod
    async def add_to_cart(self, url: str) -> None:
        """Add the listing at `url` to this vendor's cart in the logged-in
        browser session."""

    @abstractmethod
    async def proceed_to_review(self) -> dict[str, object]:
        """Advance to the order-review page and return parsed fields used
        by pre-click verification (total_cents, card_last4, exp_month,
        exp_year, card_brand, ship_zip, ship_street_number, ship_name)."""

    @abstractmethod
    async def place_order(self, token: ConfirmedPurchaseToken) -> CheckoutResult:
        """Click the place-order button. Must verify the token is valid and
        unexpired before clicking (belt-and-suspenders; the
        ConfirmationGate already verified before calling us)."""

    @abstractmethod
    async def watch_order(self, order_number: str) -> str:
        """Return current status: 'placed' | 'shipped' | 'delivered' |
        'cancelled' | 'unable_to_fulfill' | 'unknown'."""
