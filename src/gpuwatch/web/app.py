"""FastAPI app for the gpuwatch local dashboard.

Single page at / with status cards + controls + config + log tail.
Serves on localhost:8765 only (no external binding).
"""
from __future__ import annotations

import asyncio
import subprocess
import sys
from pathlib import Path

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, StreamingResponse
from fastapi.templating import Jinja2Templates

from gpuwatch.secrets import SecretKey, get_secret
from gpuwatch.settings import load_settings
from gpuwatch.state.db import open_db
from gpuwatch.state.repo import Repo
from gpuwatch.web import config_io, daemon_ctl, status as status_mod

TEMPLATES_DIR = Path(__file__).parent / "templates"
CONFIG_PATH = Path("config.toml")
LOG_PATH = Path("logs/gpuwatch.log")

templates = Jinja2Templates(directory=str(TEMPLATES_DIR))


def create_app() -> FastAPI:
    app = FastAPI(title="gpuwatch")

    @app.get("/", response_class=HTMLResponse)
    async def index(request: Request):
        settings = load_settings()
        daemon = daemon_ctl.status()
        engine = open_db(settings.data_dir / "gpuwatch.db", passphrase=None)
        repo = Repo(engine)

        vendors = []
        for vname, vcfg in sorted(settings.vendors.items()):
            vs = status_mod.vendor_status(
                repo, vendor=vname, enabled=vcfg.enabled, fetcher=vcfg.fetcher,
                url_count=len(vcfg.product_urls),
                daemon_running=daemon.running,
                max_poll_seconds=settings.scheduler.max_poll_seconds,
            )
            vendors.append(vs)

        alerts = status_mod.recent_alerts(repo, limit=20)

        # Secret presence check (for the "setup" banner).
        secrets_ok = all([
            get_secret(SecretKey.TELEGRAM_BOT_TOKEN),
            get_secret(SecretKey.TELEGRAM_CHAT_ID),
            get_secret(SecretKey.CONFIRMATION_SIGNING_KEY),
        ])

        return templates.TemplateResponse(
            request,
            "dashboard.html",
            {
                "daemon": daemon,
                "vendors": vendors,
                "alerts": alerts,
                "secrets_ok": secrets_ok,
                "simulate_choices": [v.vendor for v in vendors if v.enabled],
            },
        )

    @app.post("/api/daemon/start")
    async def daemon_start():
        try:
            s = daemon_ctl.start()
        except RuntimeError as exc:
            return JSONResponse(
                {"running": False, "pid": None, "source": "none", "error": str(exc)},
                status_code=500,
            )
        return JSONResponse({"running": s.running, "pid": s.pid, "source": s.source})

    @app.post("/api/daemon/stop")
    async def daemon_stop():
        s = daemon_ctl.stop()
        return JSONResponse({"running": s.running, "pid": s.pid, "source": s.source})

    @app.get("/api/status")
    async def api_status():
        s = daemon_ctl.status()
        return JSONResponse({"running": s.running, "pid": s.pid, "source": s.source})

    @app.post("/api/test-notify")
    async def api_test_notify():
        from gpuwatch.cli import _test_notify_impl
        tg_ok, email_ok = await _test_notify_impl()
        return JSONResponse({"telegram": tg_ok, "email": email_ok})

    @app.post("/api/vendor/{name}/test")
    async def api_vendor_test(name: str):
        """Fire a fake [TEST] Telegram alert attributed to `name`."""
        from gpuwatch.cli import send_test_alert
        try:
            ok, ms = await send_test_alert(vendor=name)
        except RuntimeError as exc:
            return JSONResponse({"sent": False, "error": str(exc), "roundtrip_ms": 0}, status_code=400)
        except Exception as exc:  # noqa: BLE001
            return JSONResponse({"sent": False, "error": str(exc), "roundtrip_ms": 0}, status_code=500)
        return JSONResponse({"sent": bool(ok), "roundtrip_ms": int(ms)})

    @app.post("/api/vendor/{name}/toggle")
    async def api_vendor_toggle(name: str):
        """Flip vendors.<name>.enabled in config.toml; return new state."""
        cfg = config_io.load(CONFIG_PATH)
        vendors_cfg = cfg.setdefault("vendors", {})
        vcfg = vendors_cfg.setdefault(name, {})
        new_state = not bool(vcfg.get("enabled", False))
        vcfg["enabled"] = new_state
        config_io.save(CONFIG_PATH, cfg)
        d = daemon_ctl.status()
        return JSONResponse({
            "enabled": new_state,
            "daemon_running": d.running,
            "restart_required": d.running,
        })

    @app.get("/api/schtasks/status")
    async def api_schtasks_status():
        """Query Windows Task Scheduler for gpuwatch + heartbeat tasks."""
        def _query(task_name: str) -> str:
            if sys.platform != "win32":
                return "unsupported"
            try:
                r = subprocess.run(
                    ["schtasks", "/Query", "/TN", task_name, "/FO", "LIST"],
                    capture_output=True, text=True, timeout=10,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                )
            except (FileNotFoundError, subprocess.TimeoutExpired):
                return "missing"
            if r.returncode != 0:
                return "missing"
            out = (r.stdout or "").lower()
            if "disabled" in out:
                return "disabled"
            return "installed"

        return JSONResponse({
            "gpuwatch": _query("gpuwatch"),
            "gpuwatch_heartbeat": _query("gpuwatch-heartbeat"),
        })

    @app.post("/api/simulate-instock")
    async def api_simulate(vendor: str = Form(...)):
        # Spawn subprocess so we don't block the web request.
        creationflags = 0
        if sys.platform == "win32":
            creationflags = subprocess.CREATE_NEW_CONSOLE
        subprocess.Popen(
            [sys.executable, "-m", "gpuwatch", "simulate-instock", "--vendor", vendor],
            creationflags=creationflags,
        )
        return JSONResponse({"started": True, "vendor": vendor})

    @app.get("/config", response_class=HTMLResponse)
    async def config_get(request: Request):
        cfg = config_io.load(CONFIG_PATH)
        return templates.TemplateResponse(
            request, "config.html", {"cfg": cfg}
        )

    @app.post("/config")
    async def config_post(request: Request):
        form = await request.form()
        cfg = config_io.load(CONFIG_PATH)
        cfg.setdefault("general", {})
        cfg.setdefault("ship_to", {})
        cfg.setdefault("payment", {})
        cfg.setdefault("scheduler", {})
        cfg.setdefault("notifications", {})
        cfg.setdefault("observability", {})
        cfg.setdefault("vendors", {})

        cfg["general"]["timezone"] = form.get("timezone", "").strip() or "America/New_York"
        cfg["general"]["dry_run_default"] = form.get("dry_run_default") == "on"

        name_raw = (form.get("ship_name") or "").strip()
        if "," in name_raw:
            cfg["ship_to"]["name"] = [n.strip() for n in name_raw.split(",") if n.strip()]
        else:
            cfg["ship_to"]["name"] = name_raw
        cfg["ship_to"]["street_number"] = (form.get("ship_street_number") or "").strip()
        cfg["ship_to"]["zip"] = (form.get("ship_zip") or "").strip()

        cfg["payment"]["card_last4"] = (form.get("card_last4") or "").strip()
        cfg["payment"]["card_exp_month"] = int(form.get("card_exp_month") or 0)
        cfg["payment"]["card_exp_year"] = int(form.get("card_exp_year") or 0)
        cfg["payment"]["card_brand"] = (form.get("card_brand") or "").strip()

        cfg["scheduler"]["min_poll_seconds"] = int(form.get("min_poll_seconds") or 45)
        cfg["scheduler"]["max_poll_seconds"] = int(form.get("max_poll_seconds") or 180)
        cfg["scheduler"]["absolute_min_seconds"] = 30

        # Vendors: enabled checkboxes + URLs + fetcher
        known_vendors = [
            "bestbuy", "newegg", "bhphoto", "microcenter", "amazon",
            "nvidia_marketplace", "asus", "msi", "gigabyte", "pny", "zotac",
        ]
        for v in known_vendors:
            cfg["vendors"].setdefault(v, {})
            cfg["vendors"][v]["enabled"] = form.get(f"{v}_enabled") == "on"
            cfg["vendors"][v]["fetcher"] = form.get(f"{v}_fetcher") or "http"
            cfg["vendors"][v]["nodriver_headless"] = form.get(f"{v}_nodriver_headless") == "on"
            urls_text = (form.get(f"{v}_urls") or "").strip()
            urls = [u.strip() for u in urls_text.splitlines() if u.strip()]
            cfg["vendors"][v]["product_urls"] = urls

        config_io.save(CONFIG_PATH, cfg)
        return RedirectResponse(url="/", status_code=303)

    @app.get("/logs/stream")
    async def logs_stream(request: Request):
        """Server-Sent Events stream that tails the daemon log file."""

        async def tail():
            LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
            LOG_PATH.touch(exist_ok=True)
            with LOG_PATH.open("r", encoding="utf-8", errors="replace") as fh:
                # Start near the end; show last ~100 lines then tail.
                fh.seek(0, 2)
                end = fh.tell()
                fh.seek(max(0, end - 16_000))
                _ = fh.read()  # discard partial
                while True:
                    if await request.is_disconnected():
                        break
                    line = fh.readline()
                    if not line:
                        await asyncio.sleep(0.5)
                        continue
                    payload = line.rstrip("\n").replace("\r", "")
                    # SSE data: must not contain raw newlines; we already stripped.
                    yield f"data: {payload}\n\n"

        return StreamingResponse(tail(), media_type="text/event-stream")

    @app.get("/logs/recent")
    async def logs_recent():
        if not LOG_PATH.exists():
            return JSONResponse({"lines": []})
        lines = LOG_PATH.read_text(encoding="utf-8", errors="replace").splitlines()[-200:]
        return JSONResponse({"lines": lines})

    return app
