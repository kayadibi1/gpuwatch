from __future__ import annotations

from gpuwatch.vendors.registry import list_adapters, register_all_adapters, reset_registry


def test_all_adapters_registered() -> None:
    register_all_adapters()
    names = set(list_adapters())
    expected = {
        "bestbuy", "newegg", "bhphoto", "microcenter", "amazon",
        "nvidia_marketplace", "asus", "msi", "gigabyte", "pny", "zotac",
        "walmart", "costco",
    }
    assert expected <= names
    reset_registry()
