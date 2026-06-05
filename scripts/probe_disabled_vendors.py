"""Probe disabled vendors with nodriver+headful to see if detection works.

For each vendor, opens its 5090 product URL in a real Chromium, checks
whether the page loads, JSON-LD parses, and the condition verifier +
matcher agree. Reports a summary so we can decide which to re-enable.
"""
from __future__ import annotations

import asyncio
import tempfile
from dataclasses import dataclass
from pathlib import Path

from gpuwatch.core.condition_verifier import ConditionSignals, ConditionVerifier
from gpuwatch.net.nodriver_fetcher import GpuwatchNodriverFetcher
from gpuwatch.vendors._http_adapter import parse_product_page
from gpuwatch.vendors._selectors import load_selectors
from gpuwatch.vendors.matcher import classify


@dataclass
class Probe:
    vendor: str
    url: str
    ships_from: str


PROBES = [
    Probe(
        vendor="bestbuy",
        url="https://www.bestbuy.com/product/nvidia-geforce-rtx-5090-32gb-gddr7-founders-edition-graphics-card-dark-gun-metal/J3GWYHGPCP",
        ships_from="Best Buy",
    ),
    Probe(
        vendor="amazon",
        url="https://www.amazon.com/dp/B0DYDY8KSC",
        ships_from="Amazon.com",
    ),
    Probe(
        vendor="walmart",
        url="https://www.walmart.com/ip/ASUS-NVIDIA-GeForce-RTX-5090-TUF-Gaming-Overclocked-Triple-Fan-32GB-GDDR7-PCIe-5-0-Graphics-Card/15429800604",
        ships_from="Walmart.com",
    ),
    Probe(
        vendor="gigabyte",
        url="https://www.gigabyte.com/us/Graphics-Card/GV-N5090AORUS-IF-32GD",
        ships_from="GIGABYTE",
    ),
]


async def run_one(p: Probe, tmpdir: Path) -> None:
    nd = GpuwatchNodriverFetcher(
        vendor=p.vendor, sessions_root=tmpdir,
        headless=False, nav_timeout_s=60, wait_after_load_s=5,
    )
    print(f"\n=== {p.vendor} ===")
    print(f"url: {p.url}")
    try:
        r = await nd.get(p.url)
        html = r.text
        print(f"bytes: {len(html):,}  status: {r.status_code}")
        sel_path = Path(f"src/gpuwatch/vendors/{p.vendor}/selectors.yaml")
        if not sel_path.exists():
            print(f"  NO selectors.yaml for {p.vendor} — skipping parse")
            return
        selectors = load_selectors(sel_path)
        parsed = parse_product_page(
            html=html, url=p.url, vendor=p.vendor,
            selectors=selectors, ships_from_default=p.ships_from,
        )
        if parsed is None:
            print("  PARSE FAIL — neither JSON-LD nor DOM extracted product")
            return
        print(f"  title: {parsed.title[:80]!r}")
        print(f"  price_cents: {parsed.price_cents}")
        print(f"  in_stock: {parsed.in_stock}")
        print(f"  sold_by: {(parsed.signals.sold_by or '')[:80]!r}")
        vres = ConditionVerifier().verify(parsed.signals)
        print(f"  verifier: condition={vres.condition.value} passed={vres.passed} reason={vres.reject_reason!r}")
        match = classify(title=parsed.title, price_cents=parsed.price_cents)
        print(f"  matcher: matches={match.matches} tier={match.tier.name if match.tier else None} reason={match.reason!r}")
    except Exception as exc:
        print(f"  ERROR: {type(exc).__name__}: {str(exc)[:200]}")
    finally:
        try:
            await nd.aclose()
        except Exception:
            pass


async def main() -> None:
    with tempfile.TemporaryDirectory() as td:
        for p in PROBES:
            await run_one(p, Path(td))


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
