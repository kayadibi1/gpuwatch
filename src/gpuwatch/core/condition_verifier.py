"""Condition & seller verifier — invariant 6 from the design spec.

Fail-closed: if we cannot *affirmatively prove* the item is new AND sold by
the vendor itself, we reject. Four independent signals must all agree:

    1. URL path blocklist
    2. JSON-LD Product schema itemCondition == NewCondition
    3. Page text (title + breadcrumb + any badge) free of blocklist keywords
    4. Seller & fulfillment match vendor's first-party entity

The verifier is a pure function; it takes a ConditionSignals dataclass
and returns a VerifierResult. All I/O (fetching the page, parsing
JSON-LD, parsing DOM selectors) happens in vendor adapters in Phase 2.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel

from gpuwatch.core.types import Condition


class ConditionSignals(BaseModel):
    """All inputs the verifier needs. Populated by vendor adapters."""

    vendor: str
    url: str
    page_text: str
    breadcrumb_text: str = ""
    jsonld_condition: str | None = None
    sold_by: str | None = None
    ships_from: str | None = None


@dataclass(frozen=True, slots=True)
class VerifierResult:
    condition: Condition
    passed: bool
    reject_reason: str = ""


# ── URL blocklists ────────────────────────────────────────────────────────
_URL_BLOCK = {
    "bestbuy": [
        r"/site/open-box/",
        r"/site/searchpage\.jsp\?.*refurbished",
    ],
    "newegg": [
        r"/open-box/",
        r"/refurbished/",
    ],
    "amazon": [
        r"/warehouse-deals/",
        r"/amazonrenewed/",
    ],
    "microcenter": [
        r"/category/open-box/",
    ],
    "bhphoto": [
        r"/used/",
    ],
    "nvidia_marketplace": [],
    "asus": [],
    "msi": [],
    "gigabyte": [],
    "pny": [],
    "zotac": [],
    "walmart": [],
    "costco": [],
}

# ── Seller allowlists ─────────────────────────────────────────────────────
# Exact-match "Sold by" strings that indicate first-party sale.
# Case-insensitive; trimmed before compare.
_SOLD_BY_ALLOW = {
    "bestbuy": {"best buy"},
    "newegg": {"newegg"},
    "amazon": {"amazon.com"},
    "microcenter": None,        # always first-party
    "bhphoto": None,
    "nvidia_marketplace": None, # partner allowlist checked elsewhere
    "asus": None,
    "msi": None,
    "gigabyte": None,
    "pny": None,
    "zotac": None,
    "walmart": {"walmart.com"},
    "costco": None,
}

# "Sold by" strings that explicitly indicate a non-first-party sale even if
# the top-level name looks right. Any substring match → reject.
_SOLD_BY_DENY_SUBSTRINGS = [
    "amazon warehouse",
    "amazon renewed",
    "newegg marketplace",
    "best buy marketplace",
    "marketplace seller",
    "walmart marketplace",
    "walmart restored",
]

_SHIPS_FROM_ALLOW = {
    "amazon": {"amazon.com"},
    "newegg": {"newegg"},
    "walmart": {"walmart.com"},
}

# ── Keyword blocklist ─────────────────────────────────────────────────────
_BLOCK_KEYWORDS = [
    "open box",
    "open-box",
    "openbox",
    "refurbished",
    "refurb",
    "renewed",
    "used",
    "pre-owned",
    "preowned",
    "certified pre-owned",
    "geek squad certified",
    "warehouse deal",
    "b-stock",
    "like new",
    "scratch and dent",
    "s&d",
    "second chance",
    "clearance-sold-as-is",
]
_BLOCK_RE = re.compile(
    r"(?i)\b(" + "|".join(re.escape(k) for k in _BLOCK_KEYWORDS) + r")\b"
)

# Openbox-mode blocklist: we EXPECT "open box" / "like new" phrases on the
# page, so those must NOT trigger rejection. Refurb / used / b-stock still
# reject, because open-box != refurb.
_OPENBOX_BLOCK_KEYWORDS = [
    "refurbished",
    "refurb",
    "renewed",
    "used",
    "pre-owned",
    "preowned",
    "certified pre-owned",
    "geek squad certified",
    "warehouse deal",
    "b-stock",
    "scratch and dent",
    "s&d",
    "second chance",
    "clearance-sold-as-is",
]
_OPENBOX_BLOCK_RE = re.compile(
    r"(?i)\b(" + "|".join(re.escape(k) for k in _OPENBOX_BLOCK_KEYWORDS) + r")\b"
)

# ── JSON-LD condition mapping ─────────────────────────────────────────────
_JSONLD_CONDITION_MAP = {
    "https://schema.org/NewCondition": Condition.NEW_FIRST_PARTY,
    "https://schema.org/UsedCondition": Condition.USED,
    "https://schema.org/RefurbishedCondition": Condition.REFURBISHED,
    "https://schema.org/DamagedCondition": Condition.OPEN_BOX,
}


class ConditionVerifier:
    """Pure-function verifier. Construct once; call verify() per listing."""

    def verify(
        self,
        signals: ConditionSignals,
        mode: Literal["new", "openbox"] = "new",
    ) -> VerifierResult:
        vendor = signals.vendor

        # Unknown vendor → fail closed.
        if vendor not in _URL_BLOCK:
            return VerifierResult(
                condition=Condition.UNKNOWN,
                passed=False,
                reject_reason=f"unknown vendor: {vendor}",
            )

        # Signal 1: URL blocklist. In openbox mode the open-box URLs are
        # expected (that's the whole point), so this signal is skipped.
        if mode == "new":
            for pat in _URL_BLOCK[vendor]:
                if re.search(pat, signals.url, re.IGNORECASE):
                    return VerifierResult(
                        condition=Condition.OPEN_BOX,
                        passed=False,
                        reject_reason=f"url blocklist hit: {pat}",
                    )

        # Signal 2: JSON-LD condition.
        if signals.jsonld_condition is None:
            return VerifierResult(
                condition=Condition.UNKNOWN,
                passed=False,
                reject_reason="jsonld itemCondition missing",
            )
        jsonld_cond = _JSONLD_CONDITION_MAP.get(signals.jsonld_condition)
        if jsonld_cond is None:
            return VerifierResult(
                condition=Condition.UNKNOWN,
                passed=False,
                reject_reason=f"unrecognized jsonld condition: {signals.jsonld_condition}",
            )
        if mode == "openbox":
            # Openbox mode: accept NewCondition OR DamagedCondition (open-box
            # listings are often tagged DamagedCondition). Used/Refurbished
            # still reject.
            if jsonld_cond not in (Condition.NEW_FIRST_PARTY, Condition.OPEN_BOX):
                return VerifierResult(
                    condition=jsonld_cond,
                    passed=False,
                    reject_reason=f"jsonld says: {jsonld_cond}",
                )
        else:
            if jsonld_cond is not Condition.NEW_FIRST_PARTY:
                return VerifierResult(
                    condition=jsonld_cond,
                    passed=False,
                    reject_reason=f"jsonld says: {jsonld_cond}",
                )

        # Signal 3: Keyword blocklist on combined text.
        combined = f"{signals.page_text} {signals.breadcrumb_text}"
        block_re = _OPENBOX_BLOCK_RE if mode == "openbox" else _BLOCK_RE
        m = block_re.search(combined)
        if m:
            return VerifierResult(
                condition=Condition.OPEN_BOX,
                passed=False,
                reject_reason=f"keyword blocklist hit: {m.group(1)}",
            )

        # Signal 4: Seller & fulfillment.
        allow = _SOLD_BY_ALLOW.get(vendor)
        if allow is not None:
            sold_by_norm = (signals.sold_by or "").strip().lower()
            if not sold_by_norm:
                return VerifierResult(
                    condition=Condition.UNKNOWN,
                    passed=False,
                    reject_reason="sold_by missing",
                )
            for deny in _SOLD_BY_DENY_SUBSTRINGS:
                if deny in sold_by_norm:
                    return VerifierResult(
                        condition=Condition.MARKETPLACE,
                        passed=False,
                        reject_reason=f"sold_by deny: {deny}",
                    )
            # Substring match: real-world seller text is often "Sold and
            # shipped by<Vendor>.com" with surrounding words. Accept any
            # allowlist entry that appears as a substring. Deny list above
            # still wins (already substring-matched) so a vendor string
            # like "Walmart Marketplace Seller" is caught there first.
            if not any(a in sold_by_norm for a in allow):
                return VerifierResult(
                    condition=Condition.MARKETPLACE,
                    passed=False,
                    reject_reason=f"sold_by {sold_by_norm!r} not in allowlist {sorted(allow)}",
                )

        ships_allow = _SHIPS_FROM_ALLOW.get(vendor)
        if ships_allow is not None:
            ships_norm = (signals.ships_from or "").strip().lower()
            if not any(a in ships_norm for a in ships_allow):
                return VerifierResult(
                    condition=Condition.MARKETPLACE,
                    passed=False,
                    reject_reason=f"ships_from {ships_norm!r} not in allowlist",
                )

        return VerifierResult(condition=Condition.NEW_FIRST_PARTY, passed=True)
