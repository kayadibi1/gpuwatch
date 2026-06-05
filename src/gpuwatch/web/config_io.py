"""Read / write config.toml from the web UI.

Preserves the overall structure but regenerates comments from a template.
Not a merge-aware editor — overwrites the file with the edited values.
"""
from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


def load(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    return tomllib.loads(path.read_text(encoding="utf-8"))


def _q(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _quote_list(items: list[str]) -> str:
    if not items:
        return "[]"
    lines = ["["]
    for item in items:
        lines.append(f"  {_q(item)},")
    lines.append("]")
    return "\n".join(lines)


def save(path: Path, cfg: dict[str, Any]) -> None:
    general = cfg.get("general", {})
    ship = cfg.get("ship_to", {})
    pay = cfg.get("payment", {})
    sched = cfg.get("scheduler", {})
    notif = cfg.get("notifications", {})
    obs = cfg.get("observability", {})
    vendors = cfg.get("vendors", {})

    lines: list[str] = []
    lines.append("# gpuwatch non-secret runtime configuration.")
    lines.append("# NOTE: this file is gitignored. config.toml.example is the tracked template.")
    lines.append("")
    lines.append("[general]")
    lines.append(f'timezone = {_q(general.get("timezone", "America/Los_Angeles"))}')
    lines.append(f'dry_run_default = {str(general.get("dry_run_default", True)).lower()}')
    lines.append("")
    lines.append("[ship_to]")
    name = ship.get("name", "")
    if isinstance(name, list):
        lines.append("name = [")
        for n in name:
            lines.append(f"  {_q(n)},")
        lines.append("]")
    else:
        lines.append(f"name = {_q(str(name))}")
    lines.append(f'street_number = {_q(str(ship.get("street_number", "")))}')
    lines.append(f'zip = {_q(str(ship.get("zip", "")))}')
    lines.append("")
    lines.append("[payment]")
    lines.append(f'card_last4 = {_q(str(pay.get("card_last4", "")))}')
    lines.append(f'card_exp_month = {int(pay.get("card_exp_month", 0))}')
    lines.append(f'card_exp_year = {int(pay.get("card_exp_year", 0))}')
    lines.append(f'card_brand = {_q(str(pay.get("card_brand", "")))}')
    lines.append("")
    lines.append("[scheduler]")
    lines.append(f'min_poll_seconds = {int(sched.get("min_poll_seconds", 45))}')
    lines.append(f'max_poll_seconds = {int(sched.get("max_poll_seconds", 180))}')
    lines.append(f'absolute_min_seconds = {int(sched.get("absolute_min_seconds", 30))}')
    lines.append("")
    lines.append("[notifications]")
    lines.append(f'primary = {_q(str(notif.get("primary", "telegram")))}')
    lines.append(f'fallback = {_q(str(notif.get("fallback", "email")))}')
    lines.append("")
    lines.append("[observability]")
    lines.append(f'prometheus_enabled = {str(obs.get("prometheus_enabled", False)).lower()}')
    lines.append(f'prometheus_port = {int(obs.get("prometheus_port", 9090))}')
    lines.append(f'daily_summary_hour = {int(obs.get("daily_summary_hour", 9))}')
    lines.append("")

    for vname in sorted(vendors.keys()):
        v = vendors[vname]
        lines.append(f"[vendors.{vname}]")
        lines.append(f'enabled = {str(v.get("enabled", False)).lower()}')
        lines.append(f'fetcher = {_q(str(v.get("fetcher", "http")))}')
        if v.get("fetcher") == "nodriver":
            lines.append(f'nodriver_headless = {str(v.get("nodriver_headless", True)).lower()}')
        lines.append(f'full_auto_after_first = {str(v.get("full_auto_after_first", False)).lower()}')
        urls = v.get("product_urls", []) or []
        if not isinstance(urls, list):
            urls = []
        if urls:
            lines.append("product_urls = [")
            for u in urls:
                lines.append(f"  {_q(u)},")
            lines.append("]")
        else:
            lines.append("product_urls = []")
        ob_urls = v.get("openbox_urls", []) or []
        if not isinstance(ob_urls, list):
            ob_urls = []
        if ob_urls:
            lines.append("openbox_urls = [")
            for u in ob_urls:
                lines.append(f"  {_q(u)},")
            lines.append("]")
        else:
            lines.append("openbox_urls = []")
        if "skip_double_check" in v:
            lines.append(f'skip_double_check = {str(v.get("skip_double_check", False)).lower()}')
        lines.append("")

    path.write_text("\n".join(lines), encoding="utf-8")
