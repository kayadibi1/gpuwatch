"""Product matcher — tiered classification for RTX 5090 listings.

Tier 1: NVIDIA Founders Edition, ≤ $1,999.99
Tier 2: Any AIB (ASUS, MSI, Gigabyte, PNY, Zotac, EVGA, etc.), ≤ $2,800

Rejections:
- Any other GPU model (5080, 4090, 7900 XTX, ...)
- Laptop / Mobile variants
- Accessories (backplates, thermal pads, brackets)
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from enum import IntEnum
from typing import Literal


class MatchTier(IntEnum):
    """Lower value = higher priority (used for notification ordering)."""

    FE = 1
    AIB = 2


# Alert caps. Independent from core.guardrails MAX_PER_TX_CENTS: those
# gate auto-checkout, these gate notifications. User opted into wider
# alert caps than auto-buy caps -- wants to see deals above the auto-buy
# threshold so they can manually decide.
FE_CAP_CENTS: int = 2_500_00
AIB_CAP_CENTS: int = 3_000_00
OPENBOX_CAP_CENTS: int = 3_000_00

_RTX_5090_RE = re.compile(r"\brtx\s*5090\b", re.IGNORECASE)
_FE_RE = re.compile(r"\b(founders\s*edition|fe)\b", re.IGNORECASE)
# Reject phrases that indicate laptop / mobile / non-GPU.
_REJECT_RES = [
    re.compile(r"\blaptop\b", re.IGNORECASE),
    re.compile(r"\bmobile\b", re.IGNORECASE),
    re.compile(r"\bthermal\s*pad\b", re.IGNORECASE),
    re.compile(r"\bbackplate\b", re.IGNORECASE),
    re.compile(r"\bbracket\b", re.IGNORECASE),
    re.compile(r"\bwaterblock\b(?!.*\brtx\s*5090\b.*\bfull\b)", re.IGNORECASE),
    re.compile(r"\bsticker\b", re.IGNORECASE),
]
# AIB brand heuristic — any of these in the title qualifies as AIB.
_AIB_BRANDS = [
    "asus", "msi", "gigabyte", "aorus", "pny", "zotac", "evga",
    "inno3d", "palit", "galax", "manli", "colorful", "gainward",
]


@dataclass(frozen=True, slots=True)
class MatchResult:
    matches: bool
    tier: MatchTier | None = None
    brand: str | None = None
    reason: str = ""


def classify(
    *,
    title: str,
    price_cents: int | None,
    mode: Literal["new", "openbox"] = "new",
) -> MatchResult:
    if price_cents is None:
        return MatchResult(matches=False, reason="no price")

    if not _RTX_5090_RE.search(title):
        return MatchResult(matches=False, reason="not RTX 5090")

    for rej in _REJECT_RES:
        if rej.search(title):
            return MatchResult(matches=False, reason=f"rejected keyword: {rej.pattern}")

    if mode == "openbox":
        # Openbox: FE-vs-AIB distinction doesn't matter (we're not competing
        # for MSRP Founders at retail); accept any recognized AIB brand OR
        # Founders/FE title, capped at OPENBOX_CAP_CENTS.
        title_lower = title.lower()
        brand = next((b for b in _AIB_BRANDS if b in title_lower), None)
        if brand is None and _FE_RE.search(title):
            brand = "fe"
        if brand is None:
            return MatchResult(matches=False, reason="no recognized brand (openbox)")
        if price_cents > OPENBOX_CAP_CENTS:
            return MatchResult(
                matches=False,
                reason=(
                    f"open-box price ${price_cents/100:.2f} "
                    f"above cap ${OPENBOX_CAP_CENTS/100:.2f}"
                ),
            )
        return MatchResult(matches=True, tier=MatchTier.AIB, brand=brand.upper())

    is_fe = bool(_FE_RE.search(title))
    if is_fe:
        if price_cents <= FE_CAP_CENTS:
            return MatchResult(matches=True, tier=MatchTier.FE, brand="FE")
        return MatchResult(
            matches=False,
            reason=f"FE price ${price_cents/100:.2f} above cap ${FE_CAP_CENTS/100:.2f}",
        )

    title_lower = title.lower()
    brand = next((b for b in _AIB_BRANDS if b in title_lower), None)
    if brand is None:
        return MatchResult(matches=False, reason="no recognized AIB brand and not FE")
    if price_cents > AIB_CAP_CENTS:
        return MatchResult(
            matches=False,
            reason=f"AIB price ${price_cents/100:.2f} above cap ${AIB_CAP_CENTS/100:.2f}",
        )
    return MatchResult(matches=True, tier=MatchTier.AIB, brand=brand.upper())
