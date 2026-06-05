"""Open a headful browser for a named vendor so you can log in once.

Launches Chromium with the persistent user-data-dir for the vendor.
Log in normally, save your card + shipping address, tick "Remember me".
When done, come back to this terminal and press Enter — the script
cleanly closes the browser, preserving your session cookies on disk.

Usage:
    uv run python scripts/vendor_login.py --vendor bestbuy
    uv run python scripts/vendor_login.py --vendor newegg
    ... etc

After the first login per vendor, gpuwatch detection and (later)
checkout will reuse this session.
"""
from __future__ import annotations

import argparse
import asyncio
from pathlib import Path

from gpuwatch.browser.session import BrowserSessionConfig, browser_session

_LANDING = {
    "bestbuy":            "https://www.bestbuy.com/identity/signin",
    "newegg":             "https://secure.newegg.com/Login/SignIn",
    "bhphoto":            "https://www.bhphotovideo.com/find/signup.jsp",
    "microcenter":        "https://www.microcenter.com/site/customer/login.aspx",
    "amazon":             "https://www.amazon.com/ap/signin",
    "nvidia_marketplace": "https://marketplace.nvidia.com/en-us/consumer/graphics-cards/",
    "asus":               "https://www.asus.com/us/account/signin/",
    "msi":                "https://us.msi.com/user/login",
    "gigabyte":           "https://www.gigabyte.com/Member/SignIn",
    "pny":                "https://www.pny.com/account/login",
    "zotac":              "https://www.zotac.com/us/login",
}


async def _run(vendor: str, url: str | None) -> None:
    target = url or _LANDING.get(vendor)
    if target is None:
        print(f"[login] no default landing URL for {vendor}; pass --url explicitly")
        return
    cfg = BrowserSessionConfig(
        vendor=vendor,
        sessions_root=Path("sessions"),
        screenshots_dir=Path("screenshots"),
        headless=False,
    )
    async with browser_session(cfg) as context:
        page = await context.new_page()
        await page.goto(target, wait_until="domcontentloaded", timeout=60_000)
        print(f"[login] Chrome is open at {target}")
        print("[login] Log in, save your card + address, tick 'Remember me'.")
        print("[login] Press Enter here when you're done to close cleanly.")
        try:
            await asyncio.to_thread(input, "")
        except (EOFError, KeyboardInterrupt):
            pass
        print(f"[login] closing. Session saved to sessions/{vendor}/")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--vendor", required=True, choices=sorted(_LANDING.keys()))
    p.add_argument("--url", help="Override the default landing URL.")
    args = p.parse_args()
    asyncio.run(_run(args.vendor, args.url))


if __name__ == "__main__":
    main()
