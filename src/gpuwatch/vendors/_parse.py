"""HTML parsing utilities shared by vendor adapters.

Primary path: JSON-LD Product schema. Fast, stable, rarely changes.
Fallback path: CSS selectors via selectolax.

Price parsing is strict and fail-closed — a malformed value returns None,
never 0 or a partial number.
"""
from __future__ import annotations

import json
import re
from typing import Any

from selectolax.parser import HTMLParser

_SCRIPT_RE = re.compile(
    r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
    re.IGNORECASE | re.DOTALL,
)
_PRICE_RE = re.compile(r"^\s*\$?\s*([\d,]+)(?:\.(\d{1,2}))?\s*$")


def extract_jsonld_product(html: str) -> dict[str, Any] | None:
    """Find the first JSON-LD Product node in the document, handling @graph wrappers.

    Returns None if no Product node exists or all scripts are malformed.
    """
    for match in _SCRIPT_RE.finditer(html):
        raw = match.group(1).strip()
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            continue
        node = _find_product(parsed)
        if node is not None:
            return node
    return None


def _find_product(data: Any) -> dict[str, Any] | None:
    if isinstance(data, dict):
        t = data.get("@type")
        if t == "Product" or (isinstance(t, list) and "Product" in t):
            return data
        graph = data.get("@graph")
        if isinstance(graph, list):
            for item in graph:
                p = _find_product(item)
                if p is not None:
                    return p
    elif isinstance(data, list):
        for item in data:
            p = _find_product(item)
            if p is not None:
                return p
    return None


def parse_price_to_cents(value: str | None) -> int | None:
    """Parse a price string to integer cents. Fail-closed on anything weird.

    Accepted: "1999", "1999.00", "1,999.99", "$2,799.99"
    Rejected: "", "$", "see cart", None, "TBD"
    """
    if value is None:
        return None
    s = str(value).strip()
    if not s:
        return None
    m = _PRICE_RE.match(s)
    if m is None:
        return None
    whole = m.group(1).replace(",", "")
    frac = m.group(2) or "00"
    if not whole.isdigit():
        return None
    cents = int(whole) * 100 + int(frac.ljust(2, "0")[:2])
    return cents


def select_text(html_or_node: str | HTMLParser, selector: str) -> str | None:
    """Return stripped text of first matching element, or None."""
    tree = html_or_node if isinstance(html_or_node, HTMLParser) else HTMLParser(html_or_node)
    node = tree.css_first(selector)
    if node is None:
        return None
    text = node.text(strip=True)
    return text if text else None
