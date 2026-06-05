"""Shared HTTP-scrape scaffolding for vendor adapters.

`parse_product_page()` takes the fetched HTML and vendor-specific
`Selectors`, then:

  1. Tries JSON-LD Product parse (primary).
  2. Falls back to CSS selector parse (DOM).
  3. Returns `ParsedListing` with enough data to build a `CheckResult`
     and a `ConditionSignals` for the verifier.

Returns None when neither path yields enough data — the caller logs
this as a parse failure and the observation is not recorded.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import structlog
from selectolax.parser import HTMLParser

from gpuwatch.core.condition_verifier import ConditionSignals
from gpuwatch.vendors._parse import (
    extract_jsonld_product,
    parse_price_to_cents,
    select_text,
)
from gpuwatch.vendors._selectors import Selectors

log = structlog.get_logger(__name__)


@dataclass(frozen=True, slots=True)
class ParsedListing:
    title: str
    price_cents: int | None
    in_stock: bool
    signals: ConditionSignals


def parse_product_page(
    *,
    html: str,
    url: str,
    vendor: str,
    selectors: Selectors,
    ships_from_default: str | None = None,
) -> ParsedListing | None:
    jsonld = extract_jsonld_product(html)
    if jsonld is not None:
        parsed = _from_jsonld(jsonld, url=url, vendor=vendor, html=html,
                              selectors=selectors,
                              ships_from_default=ships_from_default)
        if parsed is not None:
            return parsed
    dom = _from_dom(html=html, url=url, vendor=vendor,
                    selectors=selectors,
                    ships_from_default=ships_from_default)
    if dom is not None:
        return dom

    # Diagnostic log: parse completely failed. Dump html length +
    # first 300 chars of text to distinguish CF-challenge pages
    # ("Just a moment...") from real pages with wrong selectors.
    try:
        text_preview = HTMLParser(html).text(separator=" ", strip=True)[:300]
    except Exception:  # noqa: BLE001
        text_preview = html[:300]
    log.warning(
        "parse.failed",
        vendor=vendor,
        url=url,
        html_bytes=len(html),
        has_jsonld=jsonld is not None,
        text_preview=text_preview,
    )
    return None


def _from_jsonld(
    node: dict[str, Any],
    *,
    url: str,
    vendor: str,
    html: str,
    selectors: Selectors,
    ships_from_default: str | None,
) -> ParsedListing | None:
    title = str(node.get("name") or "").strip()
    if not title:
        return None
    offers = node.get("offers") or {}
    if isinstance(offers, list):
        offers = offers[0] if offers else {}

    price_raw = offers.get("price") if isinstance(offers, dict) else None
    price_cents = parse_price_to_cents(str(price_raw) if price_raw is not None else None)

    availability = offers.get("availability") if isinstance(offers, dict) else None
    in_stock = isinstance(availability, str) and "InStock" in availability

    # Cross-check #1: availableDeliveryMethod = [] means no delivery options,
    # typically Best Buy's signal that the item is actually out of stock even
    # though availability still says InStock (their JSON-LD is often stale).
    if in_stock and isinstance(offers, dict):
        delivery = offers.get("availableDeliveryMethod")
        if isinstance(delivery, list) and len(delivery) == 0:
            in_stock = False

    # Cross-check #2: DOM availability selector text contains a definitive
    # OOS phrase. JSON-LD can say InStock while the buy button literally
    # reads "Sold Out" / "Notify Me" / "Unavailable Nearby" etc. Trust the
    # rendered button over the JSON.
    if in_stock:
        avail_text = (select_text(html, selectors.availability) or "").lower()
        _OOS_KEYS = (
            "sold out", "out of stock", "currently unavailable",
            "notify me", "notify when available", "unavailable nearby",
            "coming soon",
        )
        if avail_text and any(k in avail_text for k in _OOS_KEYS):
            in_stock = False

    condition = offers.get("itemCondition") if isinstance(offers, dict) else None

    seller = offers.get("seller") if isinstance(offers, dict) else None
    sold_by = None
    if isinstance(seller, dict):
        sold_by = str(seller.get("name") or "").strip() or None
    if not sold_by:
        sold_by = select_text(html, selectors.sold_by)

    breadcrumb = select_text(html, selectors.breadcrumb) or ""

    tree = HTMLParser(html)
    page_text = tree.text(separator=" ", strip=True)[:8000]  # first 8k chars is plenty

    return ParsedListing(
        title=title,
        price_cents=price_cents,
        in_stock=in_stock,
        signals=ConditionSignals(
            vendor=vendor,
            url=url,
            page_text=page_text,
            breadcrumb_text=breadcrumb,
            jsonld_condition=condition if isinstance(condition, str) else None,
            sold_by=sold_by,
            ships_from=ships_from_default or sold_by,
        ),
    )


def _from_dom(
    *,
    html: str,
    url: str,
    vendor: str,
    selectors: Selectors,
    ships_from_default: str | None,
) -> ParsedListing | None:
    tree = HTMLParser(html)
    title = select_text(tree, selectors.title)
    if not title:
        return None
    if selectors.price_attr:
        # Vendor stores price in an attribute (e.g., Micro Center's data-price).
        node = tree.css_first(selectors.price)
        price_text = (node.attributes.get(selectors.price_attr) if node else None)
    else:
        price_text = select_text(tree, selectors.price)
    price_cents = parse_price_to_cents(price_text)
    avail_text = (select_text(tree, selectors.availability) or "").lower()
    in_stock = any(k in avail_text for k in ("in stock", "available", "add to cart"))
    sold_by = select_text(tree, selectors.sold_by)
    breadcrumb = select_text(tree, selectors.breadcrumb) or ""
    page_text = tree.text(separator=" ", strip=True)[:8000]
    return ParsedListing(
        title=title,
        price_cents=price_cents,
        in_stock=in_stock,
        signals=ConditionSignals(
            vendor=vendor,
            url=url,
            page_text=page_text,
            breadcrumb_text=breadcrumb,
            jsonld_condition=None,  # unknown from DOM alone — verifier will fail closed
            sold_by=sold_by,
            ships_from=ships_from_default or sold_by,
        ),
    )
