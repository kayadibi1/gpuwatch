from __future__ import annotations

import pytest

from gpuwatch.core.tokens import ConfirmedPurchaseToken, mint_test_token
from gpuwatch.vendors.base import (
    CheckResult,
    CheckoutResult,
    VendorAdapter,
)
from gpuwatch.vendors.registry import (
    get_adapter,
    list_adapters,
    register_adapter,
    reset_registry,
)


class FakeAdapter(VendorAdapter):
    name = "fake"

    async def check_stock(self) -> list[CheckResult]:
        return []

    async def add_to_cart(self, url: str) -> None:
        return None

    async def proceed_to_review(self) -> dict[str, object]:
        return {"total_cents": 1_00}

    async def place_order(self, token: ConfirmedPurchaseToken) -> CheckoutResult:
        return CheckoutResult(success=True, order_number="ABC")

    async def watch_order(self, order_number: str) -> str:
        return "placed"


def test_place_order_signature_requires_token() -> None:
    """Type-level guard: the name says it; signature check too."""
    import inspect
    sig = inspect.signature(FakeAdapter.place_order)
    assert "token" in sig.parameters
    ann = sig.parameters["token"].annotation
    assert ann is ConfirmedPurchaseToken or ann == "ConfirmedPurchaseToken"


def test_register_and_retrieve() -> None:
    reset_registry()
    register_adapter(FakeAdapter)
    got = get_adapter("fake")
    assert got is FakeAdapter
    assert "fake" in list_adapters()


def test_duplicate_register_raises() -> None:
    reset_registry()
    register_adapter(FakeAdapter)
    with pytest.raises(ValueError):
        register_adapter(FakeAdapter)


def test_adapter_without_name_rejected() -> None:
    class NoName(FakeAdapter):
        name = ""

    reset_registry()
    with pytest.raises(ValueError):
        register_adapter(NoName)
