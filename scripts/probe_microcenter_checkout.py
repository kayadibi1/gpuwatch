"""Walk Micro Center's cart flow and dump the DOM at each step.

Opens the logged-in nodriver session, navigates to a product URL, tries
clicking Add to Cart, then navigates cart -> checkout -> review. At each
step it logs:
  - Current URL
  - Page byte length
  - Key DOM elements (buttons with 'cart', 'checkout', 'place order' text)
  - Candidate price / total elements
  - Any address / card-ending snippets visible

Doesn't click Place Order. Safe to run in dry-run terms.

Usage:
    uv run python scripts/probe_microcenter_checkout.py
"""
from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path

from gpuwatch.net.nodriver_fetcher import GpuwatchNodriverFetcher
from selectolax.parser import HTMLParser


PRODUCT_URL = (
    "https://www.microcenter.com/product/672098/"
    "inland-displayport-male-to-displayport-male-21-cable-6-ft-black"
)


def _dump(label: str, tab, html: str) -> None:
    print(f"\n===== {label} =====")
    print(f"len: {len(html):,}")
    tree = HTMLParser(html)
    # All clickable elements mentioning cart / checkout / order
    interesting = []
    for tag in ("button", "a", "input"):
        for el in tree.css(tag):
            text = el.text(strip=True)[:80]
            combined = (text + " " + str(el.attributes)).lower()
            for needle in ("add to cart", "checkout", "place order", "cart",
                           "continue", "proceed", "pay"):
                if needle in combined:
                    attrs = {
                        k: (v[:60] if isinstance(v, str) else v)
                        for k, v in el.attributes.items()
                    }
                    interesting.append({
                        "tag": tag, "text": text, "attrs": attrs,
                    })
                    break
    # Dedup
    seen = set()
    uniq = []
    for it in interesting:
        key = (it["tag"], it["text"],
               tuple(sorted((k, str(v)[:40]) for k, v in it["attrs"].items())))
        if key in seen:
            continue
        seen.add(key)
        uniq.append(it)
    print(f"interesting-elements: {len(uniq)}")
    for it in uniq[:20]:
        print(f"  <{it['tag']}> text={it['text']!r}  attrs={it['attrs']}")
    # Price candidates
    prices = re.findall(r"\$\s?\d[\d,]*(?:\.\d{2})?", tree.text(separator=" ", strip=True))
    print(f"price-strings found (first 5): {prices[:5]}")
    # Card last4 patterns
    last4_matches = re.findall(r"(?:ending|ending in|[*x•]{4})\s*(\d{4})",
                               tree.text(separator=" ", strip=True), re.IGNORECASE)
    print(f"card-last4 candidates: {list(set(last4_matches))[:3]}")


async def main() -> None:
    nd = GpuwatchNodriverFetcher(
        vendor="microcenter",
        sessions_root=Path("sessions/_nodriver"),
        headless=False,
        nav_timeout_s=90,
        wait_after_load_s=5,
    )
    try:
        # Step 1: product page
        r = await nd.get(PRODUCT_URL)
        tab = nd._browser.main_tab if nd._browser else None  # noqa: SLF001
        _dump("1. PRODUCT PAGE", tab, r.text)

        # Step 2: click BUY-NOW button (the "Buy Now" action — fires the
        # ADDtoCART form submit AND redirects to checkout).
        if tab is not None:
            try:
                clicked = await tab.evaluate("""
                (() => {
                  const btn = document.querySelector('.BUY-NOW') ||
                              document.querySelector('button[value="Buy Now"]') ||
                              document.querySelector('input[value="Buy Now"]');
                  if (!btn) return null;
                  btn.click();
                  return btn.outerHTML.slice(0, 200);
                })()
                """)
                print(f"\n[click Buy Now] -> {clicked!r}")
                await tab.sleep(8)  # Let the redirect happen
                current = await tab.evaluate("window.location.href")
                print(f"[after Buy Now] current URL: {current!r}")
            except Exception as exc:  # noqa: BLE001
                print(f"[click Buy Now error] {exc}")

        # Step 3: dump whatever page we ended up on
        if tab is not None:
            html = await tab.get_content()
            _dump("2. AFTER BUY NOW", tab, html)

        # Step 4: try to click Checkout / Continue / Proceed to get to review
        if tab is not None:
            try:
                clicked = await tab.evaluate("""
                (() => {
                  const els = [...document.querySelectorAll('a,button,input')];
                  const hit = els.find(e => {
                    const t = (e.innerText || e.value || '').toLowerCase();
                    return (t.includes('checkout') || t.includes('continue') ||
                            t.includes('proceed to')) &&
                           !t.includes('shopping');
                  });
                  if (!hit) return null;
                  hit.click();
                  return hit.outerHTML.slice(0, 200);
                })()
                """)
                print(f"\n[click Checkout/Continue] -> {clicked!r}")
                await tab.sleep(6)
                current = await tab.evaluate("window.location.href")
                print(f"[after] current URL: {current!r}")
            except Exception as exc:  # noqa: BLE001
                print(f"[click error] {exc}")

            html = await tab.get_content()
            _dump("3. REVIEW/CHECKOUT PAGE", tab, html)

            # Write full HTML to disk for inspection.
            out = Path("data/mc-review-page.html")
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(html, encoding="utf-8")
            print(f"\n[saved full HTML] {out}")

    finally:
        await nd.aclose()


if __name__ == "__main__":
    asyncio.run(main())
