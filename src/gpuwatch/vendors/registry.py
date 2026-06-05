"""Explicit vendor-adapter registry.

No import-time magic. Each adapter module must call `register_adapter` at
module load, and the application wires up which vendor modules to import
in `main.py`. Reading the registry file tells you every adapter that's
active.
"""
from __future__ import annotations

from gpuwatch.vendors.base import VendorAdapter

_REGISTRY: dict[str, type[VendorAdapter]] = {}


def register_adapter(cls: type[VendorAdapter]) -> None:
    if not cls.name:
        raise ValueError(f"adapter {cls.__name__} has empty name")
    if cls.name in _REGISTRY:
        raise ValueError(f"adapter {cls.name!r} already registered")
    _REGISTRY[cls.name] = cls


def get_adapter(name: str) -> type[VendorAdapter]:
    return _REGISTRY[name]


def list_adapters() -> list[str]:
    return sorted(_REGISTRY.keys())


def reset_registry() -> None:
    """Test-only. Clears the registry."""
    _REGISTRY.clear()


def register_all_adapters() -> None:
    """Import + register every shipped adapter. Idempotent — calls reset first."""
    reset_registry()
    from gpuwatch.vendors.amazon.adapter import AmazonAdapter
    from gpuwatch.vendors.asus.adapter import AsusAdapter
    from gpuwatch.vendors.bestbuy.adapter import BestBuyAdapter
    from gpuwatch.vendors.bhphoto.adapter import BhPhotoAdapter
    from gpuwatch.vendors.costco.adapter import CostcoAdapter
    from gpuwatch.vendors.gigabyte.adapter import GigabyteAdapter
    from gpuwatch.vendors.microcenter.adapter import MicroCenterAdapter
    from gpuwatch.vendors.msi.adapter import MsiAdapter
    from gpuwatch.vendors.newegg.adapter import NeweggAdapter
    from gpuwatch.vendors.nvidia_marketplace.adapter import NvidiaMarketplaceAdapter
    from gpuwatch.vendors.pny.adapter import PnyAdapter
    from gpuwatch.vendors.walmart.adapter import WalmartAdapter
    from gpuwatch.vendors.zotac.adapter import ZotacAdapter

    for cls in (
        BestBuyAdapter, NeweggAdapter, BhPhotoAdapter,
        MicroCenterAdapter, AmazonAdapter, NvidiaMarketplaceAdapter,
        AsusAdapter, MsiAdapter, GigabyteAdapter, PnyAdapter, ZotacAdapter,
        WalmartAdapter, CostcoAdapter,
    ):
        register_adapter(cls)
