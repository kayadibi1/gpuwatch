"""Daily markdown summary writer.

Produces `logs/daily-YYYY-MM-DD.md` at 9am local time (scheduled elsewhere).
Contents: observation count per vendor, in-stock events, near misses, purchase
attempts by terminal state, notable errors.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import select

from gpuwatch.state.db import observations_t, purchase_attempts_t
from gpuwatch.state.repo import Repo


def write_daily_summary(*, repo: Repo, out_dir: Path, now: datetime) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    start = now - timedelta(hours=24)
    engine = repo._engine  # noqa: SLF001

    with engine.connect() as conn:
        obs_rows = conn.execute(
            select(observations_t).where(observations_t.c.ts >= start)
        ).mappings().all()
        attempt_rows = conn.execute(
            select(purchase_attempts_t).where(purchase_attempts_t.c.started_at >= start)
        ).mappings().all()

    total_obs = len(obs_rows)
    in_stock_count = sum(1 for r in obs_rows if r["in_stock"])
    by_vendor: dict[str, dict[str, int]] = {}
    for r in attempt_rows:
        v = r["vendor"]
        s = r["state"]
        by_vendor.setdefault(v, {})
        by_vendor[v][s] = by_vendor[v].get(s, 0) + 1

    lines = [f"# gpuwatch daily summary — {now:%Y-%m-%d}"]
    lines.append("")
    if total_obs == 0 and not attempt_rows:
        lines.append("No activity in the last 24h.")
    else:
        lines.append(f"- Observations: {total_obs} ({in_stock_count} in-stock)")
        lines.append(f"- Purchase attempts: {len(attempt_rows)}")
        lines.append("")
        if by_vendor:
            lines.append("## Attempts by vendor and state")
            for v, states in sorted(by_vendor.items()):
                lines.append(
                    f"- **{v}**: "
                    + ", ".join(f"{s}={c}" for s, c in sorted(states.items()))
                )
            lines.append("")
        if attempt_rows:
            lines.append("## Detail")
            for r in attempt_rows:
                amount = (r.get("final_total") or r.get("expected_total") or 0) / 100
                lines.append(
                    f"- [{r['state']}] {r['vendor']} attempt #{r['id']} "
                    f"@ ${amount:.2f}"
                    + (f" — {r['failure_reason']}" if r.get("failure_reason") else "")
                )
    path = out_dir / f"daily-{now:%Y-%m-%d}.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path
