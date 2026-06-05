"""Capture real product-page HTML into a gpuwatch test fixture.

Launches a headful Playwright Chromium against the vendor's persistent
session (so logged-in cookies apply), navigates to the URL, waits for
network idle, and writes the full rendered HTML to the fixture path.

Usage:
    uv run python scripts/capture_fixture.py \\
        --vendor bestbuy \\
        --url "https://www.bestbuy.com/site/.../6543210.p" \\
        --out tests/fixtures/bestbuy/in_stock_5090_fe.html

Tip: Run `scripts/vendor_login.py --vendor <name>` first to establish
the persistent session. Capture reuses the same `sessions/<vendor>/`
directory, so your login survives across runs.
"""
from __future__ import annotations

import argparse
import asyncio
from pathlib import Path

from gpuwatch.browser.session import BrowserSessionConfig, browser_session


async def _run(vendor: str, url: str, out: Path, wait_seconds: float) -> None:
    cfg = BrowserSessionConfig(
        vendor=vendor,
        sessions_root=Path("sessions"),
        screenshots_dir=Path("screenshots"),
        headless=False,
    )
    out.parent.mkdir(parents=True, exist_ok=True)

    async with browser_session(cfg) as context:
        page = await context.new_page()
        print(f"[capture] navigating to {url}")
        await page.goto(url, wait_until="networkidle", timeout=60_000)
        print(f"[capture] waiting {wait_seconds}s for page to settle...")
        await asyncio.sleep(wait_seconds)
        html = await page.content()
        out.write_text(html, encoding="utf-8")
        print(f"[capture] saved {len(html):,} bytes → {out}")
        await page.close()


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--vendor", required=True,
                   help="vendor key (bestbuy, newegg, bhphoto, microcenter, amazon, asus, msi, gigabyte, pny, zotac, nvidia_marketplace)")
    p.add_argument("--url", required=True, help="Product page URL to capture.")
    p.add_argument("--out", required=True, type=Path, help="Fixture file path.")
    p.add_argument("--wait", type=float, default=3.0,
                   help="Seconds to wait after networkidle (gives JS a chance to settle). Default: 3.0")
    args = p.parse_args()
    asyncio.run(_run(args.vendor, args.url, args.out, args.wait))


if __name__ == "__main__":
    main()
