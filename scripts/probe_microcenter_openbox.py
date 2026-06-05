"""Probe Micro Center's Open Box listing page to find product-card selectors.

Saves the rendered HTML to data/mc-openbox-listing.html for inspection,
and prints a quick summary of which CSS selectors match product cards.
"""
from __future__ import annotations

import asyncio
import re
import tempfile
from pathlib import Path

from gpuwatch.net.nodriver_fetcher import GpuwatchNodriverFetcher
from selectolax.parser import HTMLParser

URL = (
    "https://www.microcenter.com/search/search_results.aspx"
    "?Ntt=ssd&fq=Valuable+Links:Open+Box&storeid=029"
)


async def main() -> None:
    with tempfile.TemporaryDirectory() as td:
        nd = GpuwatchNodriverFetcher(
            vendor="microcenter",
            sessions_root=Path(td),
            headless=False,
            nav_timeout_s=60,
            wait_after_load_s=8,
        )
        try:
            r = await nd.get(URL)
            html = r.text

            out = Path("data/mc-openbox-listing.html")
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(html, encoding="utf-8")
            print(f"saved: {out} ({len(html):,} bytes)")

            tree = HTMLParser(html)
            for sel in (
                "article.product_wrapper", ".product_wrapper", "li.product_wrapper",
                "div[data-productid]", "li[data-productid]",
                ".itemClearanceRow", "[data-clearanceid]",
                ".result-list .product_wrapper", "li.product", "div.product",
            ):
                n_count = len(tree.css(sel))
                if n_count:
                    print(f"  {sel}: {n_count}")

            links = tree.css("a[href*='/product/']")
            print(f"product links: {len(links)}")
            if links:
                sample = links[0]
                print(f"  sample: href={sample.attributes.get('href')!r} text={sample.text(strip=True)[:100]!r}")

            data_prices = tree.css("[data-price]")
            print(f"data-price elements: {len(data_prices)}")

            rtx_mentions = len(re.findall(r"\brtx\s*(\d{4})\b", html, re.IGNORECASE))
            print(f"rtx XXXX mentions: {rtx_mentions}")
            models = set(re.findall(r"\brtx\s*(\d{4})\b", html, re.IGNORECASE))
            print(f"rtx models seen: {sorted(models)}")

        finally:
            try:
                await nd.aclose()
            except Exception:
                pass


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
