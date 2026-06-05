"""Per-vendor selectors YAML loader.

Each vendor module ships a `selectors.yaml` alongside its adapter.
Fields correspond to DOM locations for the DOM fallback path. JSON-LD
is tried first.
"""
from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import BaseModel


class Selectors(BaseModel):
    """Required CSS selectors for DOM fallback. Every vendor must supply these."""

    title: str
    price: str
    availability: str
    sold_by: str
    breadcrumb: str
    # Optional: if set, read price from this attribute of the element
    # matched by `price` instead of .text(). Some vendors (Micro Center)
    # expose the price as data-price="3099.99" on a non-visible element.
    price_attr: str | None = None


def load_selectors(path: Path) -> Selectors:
    if not path.exists():
        raise FileNotFoundError(path)
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return Selectors(**raw)
