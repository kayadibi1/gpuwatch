from __future__ import annotations

import pytest

from gpuwatch.vendors.matcher import (
    OPENBOX_CAP_CENTS,
    MatchResult,
    MatchTier,
    classify,
)


@pytest.mark.parametrize(
    "title,price_cents,expected_tier",
    [
        # Tier 1 — Founders Edition at or below $1,999.99
        ("NVIDIA GeForce RTX 5090 Founders Edition", 1_999_99, MatchTier.FE),
        ("NVIDIA GeForce RTX 5090 Founders Edition", 1_999_00, MatchTier.FE),
        ("NVIDIA GeForce RTX 5090 FE", 1_899_00, MatchTier.FE),
        # Tier 2 — any AIB ≤ $2,800
        ("ASUS ROG Astral RTX 5090 OC", 2_799_00, MatchTier.AIB),
        ("MSI GeForce RTX 5090 Suprim Liquid X", 2_500_00, MatchTier.AIB),
        ("Gigabyte AORUS GeForce RTX 5090 XTREME WATERFORCE", 2_799_00, MatchTier.AIB),
        ("ASUS TUF Gaming RTX 5090 16GB GDDR7", 2_099_00, MatchTier.AIB),
        ("PNY GeForce RTX 5090 OC 32GB", 2_150_00, MatchTier.AIB),
        ("Zotac Gaming GeForce RTX 5090 Trinity OC", 2_399_00, MatchTier.AIB),
        ("EVGA RTX 5090 FTW3", 2_599_00, MatchTier.AIB),
    ],
)
def test_happy_path_matches(
    title: str, price_cents: int, expected_tier: MatchTier
) -> None:
    r = classify(title=title, price_cents=price_cents)
    assert r.tier is expected_tier
    assert r.matches
    if expected_tier is MatchTier.FE:
        assert r.brand == "FE"


@pytest.mark.parametrize(
    "title",
    [
        # Not 5090
        "NVIDIA GeForce RTX 5080 Founders Edition",
        "NVIDIA GeForce RTX 4090 Founders Edition",
        "AMD Radeon RX 7900 XTX",
        # Laptop — explicitly rejected
        "ASUS ROG Strix G16 RTX 5090 Laptop GPU",
        "MSI Raider GE78 HX RTX 5090 Laptop",
        # Mobile
        "RTX 5090 Mobile",
        # Not a GPU
        "NVIDIA RTX 5090 Thermal Pad Kit",
        "RTX 5090 Backplate",
    ],
)
def test_non_5090_rejected(title: str) -> None:
    r = classify(title=title, price_cents=1_999_00)
    assert not r.matches


def test_fe_over_price_cap_rejected() -> None:
    r = classify(title="NVIDIA GeForce RTX 5090 FE", price_cents=2_600_00)
    # FE capped at $2,500; above that it's not a valid Tier 1 pickup.
    # FE is FE -- never downgraded to AIB.
    assert not r.matches


def test_aib_over_cap_rejected() -> None:
    r = classify(title="MSI RTX 5090 Suprim X", price_cents=3_100_00)
    assert not r.matches


def test_missing_price_rejected() -> None:
    r = classify(title="NVIDIA GeForce RTX 5090 FE", price_cents=None)
    assert not r.matches


def test_tier_ordering() -> None:
    """Tier 1 (FE) sorts before Tier 2 (AIB) — used by notification priority."""
    assert MatchTier.FE.value < MatchTier.AIB.value


# ── Openbox mode ────────────────────────────────────────────────────────

def test_openbox_under_cap_matches() -> None:
    r = classify(
        title="ASUS ROG Astral RTX 5090 OC",
        price_cents=OPENBOX_CAP_CENTS - 100,
        mode="openbox",
    )
    assert r.matches
    assert r.tier is MatchTier.AIB
    assert r.brand == "ASUS"


def test_openbox_over_cap_rejected() -> None:
    r = classify(
        title="ASUS ROG Astral RTX 5090 OC",
        price_cents=OPENBOX_CAP_CENTS + 100,
        mode="openbox",
    )
    assert not r.matches
    assert "open-box" in r.reason.lower() or "cap" in r.reason.lower()


def test_openbox_fe_treated_as_aib_under_openbox_cap() -> None:
    """In openbox mode, the FE/AIB distinction collapses — FE listings
    are accepted as AIB-tier matches under OPENBOX_CAP_CENTS."""
    r = classify(
        title="NVIDIA GeForce RTX 5090 Founders Edition",
        price_cents=1_899_00,
        mode="openbox",
    )
    assert r.matches
    assert r.tier is MatchTier.AIB


def test_openbox_non_5090_rejected() -> None:
    r = classify(
        title="NVIDIA GeForce RTX 5080 FE",
        price_cents=1_500_00,
        mode="openbox",
    )
    assert not r.matches


def test_openbox_laptop_rejected() -> None:
    r = classify(
        title="ASUS ROG Strix G16 RTX 5090 Laptop",
        price_cents=2_000_00,
        mode="openbox",
    )
    assert not r.matches


def test_openbox_accepts_aib_above_new_fe_cap_below_openbox_cap() -> None:
    """An AIB at $2,100 wouldn't be a FE-tier pickup but IS a valid
    openbox pickup."""
    r = classify(
        title="MSI GeForce RTX 5090 Suprim Liquid X",
        price_cents=2_100_00,
        mode="openbox",
    )
    assert r.matches
    assert r.tier is MatchTier.AIB
