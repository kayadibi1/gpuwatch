from gpuwatch.state.db import open_db
from sqlalchemy import text

from pathlib import Path
eng = open_db(Path("data/gpuwatch.db"), passphrase=None)
with eng.connect() as c:
    rows = c.execute(text("""
        SELECT l.vendor, l.title, o.ts, o.price_cents, o.in_stock, o.condition
        FROM observations o JOIN listings l ON l.id = o.listing_id
        WHERE l.vendor = 'microcenter' ORDER BY o.ts DESC LIMIT 40
    """)).all()
    for r in rows:
        print(f"{r.ts}  in_stock={r.in_stock}  ${(r.price_cents or 0)/100:>8.2f}  {r.condition}  {r.title[:60]}")
