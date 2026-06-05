"""gpuwatch command-line interface.

Subcommands:
  run                 start the scheduler + watchdog
  test-notify         send a test notification through the notifier stack
  simulate-instock    fake an in-stock event through the full pipeline
                      (stops before real cart-add)
  reset-hold          clear a purchase_attempt stuck in UNKNOWN state
  setup-secrets       interactive keyring setup

Safety: every subcommand that could spend money defaults to dry-run.
Disabling dry-run requires BOTH a --no-dry-run CLI flag AND an
--i-understand-this-will-spend-real-money flag.
"""
from __future__ import annotations

import asyncio
import sys

import click

_SPEND_ACK_FLAG = "--i-understand-this-will-spend-real-money"


@click.group(context_settings={"help_option_names": ["-h", "--help"]})
@click.version_option(package_name="gpuwatch")
def cli() -> None:
    """gpuwatch — RTX 5090 monitoring and auto-checkout tool (personal use)."""


@cli.command("run")
@click.option(
    "--dry-run/--no-dry-run",
    default=True,
    show_default=True,
    help="Dry-run mode. Disabling requires --i-understand-this-will-spend-real-money.",
)
@click.option(
    "--i-understand-this-will-spend-real-money",
    "spend_ack",
    is_flag=True,
    default=False,
    help="Required to actually spend money. Must be paired with --no-dry-run.",
)
def run(dry_run: bool, spend_ack: bool) -> None:
    """Start the detection daemon. Telegram-notify on in-stock matches.

    Phase 4 checkout auto-place is NOT wired here yet (vendor adapters
    still have TODO: USER blocks). The daemon monitors and notifies; the
    user buys manually via their logged-in browser session. Once a vendor
    adapter's cart/place-order flow is filled in, the daemon will be able
    to run full-auto for that vendor (subject to --no-dry-run etc.).
    """
    if not dry_run and not spend_ack:
        click.echo(
            "ERROR: --no-dry-run requires --i-understand-this-will-spend-real-money",
            err=True,
        )
        sys.exit(2)
    from gpuwatch.runtime import run_daemon
    try:
        asyncio.run(run_daemon(dry_run=dry_run))
    except KeyboardInterrupt:
        click.echo("interrupted")


async def _test_notify_impl() -> tuple[bool, bool]:
    """Send a canary via primary + fallback. Returns (tg_ok, email_ok).

    Reads Telegram creds + SMTP creds from the keyring. If either is
    unconfigured, its half simply reports False.
    """
    from gpuwatch.secrets import SecretKey, get_secret
    tg_ok = False
    email_ok = False
    tg_token = get_secret(SecretKey.TELEGRAM_BOT_TOKEN)
    tg_chat = get_secret(SecretKey.TELEGRAM_CHAT_ID)
    if tg_token and tg_chat:
        from gpuwatch.notify.telegram import (
            PTBTelegramTransport,
            TelegramNotifier,
            TelegramSettings,
        )
        try:
            n = TelegramNotifier(
                TelegramSettings(bot_token=tg_token, chat_id=tg_chat),
                transport=PTBTelegramTransport(tg_token),
            )
            await n.send_text("gpuwatch canary — Telegram reachable.")
            tg_ok = True
        except Exception as exc:  # noqa: BLE001
            print(f"  telegram failed: {exc}")

    host = get_secret(SecretKey.SMTP_HOST)
    port = get_secret(SecretKey.SMTP_PORT)
    user = get_secret(SecretKey.SMTP_USER)
    pw = get_secret(SecretKey.SMTP_PASSWORD)
    to = get_secret(SecretKey.EMAIL_TO)
    if all([host, port, user, pw, to]):
        from gpuwatch.notify.email import EmailNotifier, EmailSettings
        try:
            n_email = EmailNotifier(EmailSettings(
                host=host, port=int(port), user=user, password=pw,
                from_addr=user, to_addr=to,
            ))
            await n_email.send(
                subject="gpuwatch canary",
                body="Email fallback reachable.",
            )
            email_ok = True
        except Exception as exc:  # noqa: BLE001
            print(f"  email failed: {exc}")
    return tg_ok, email_ok


@cli.command("test-notify")
def test_notify() -> None:
    """Send a canary through the primary + fallback channels."""
    tg_ok, email_ok = asyncio.run(_test_notify_impl())
    print(f"telegram: {'OK' if tg_ok else 'FAIL/unconfigured'}")
    print(f"email: {'OK' if email_ok else 'FAIL/unconfigured'}")


@cli.command("test-alert")
@click.option(
    "--vendor", default="newegg",
    help="Vendor name to attribute the fake alert to (for formatting).",
)
@click.option(
    "--price", type=int, default=1999_99,
    help="Price in cents for the fake listing. Default: $1,999.99.",
)
@click.option(
    "--tier", type=click.Choice(["FE", "AIB"]), default="FE",
    help="Match tier to display. FE = Founders Edition.",
)
def test_alert(vendor: str, price: int, tier: str) -> None:
    """Send a fake [IN STOCK] Telegram alert identical to a real match.

    Proves the notification path is wired end-to-end with the exact
    format a real drop would produce. Time from this command's
    completion to the ping arriving on your phone is your baseline
    alert latency (excluding polling delay).
    """
    import time
    asyncio.run(_test_alert_impl(vendor, price, tier))


async def send_test_alert(
    *, vendor: str, price: int = 199999, tier: str = "FE",
) -> tuple[bool, int]:
    """Send a fake [TEST] Telegram alert and return (sent, roundtrip_ms).

    Shared between the CLI `test-alert` command and the web
    `/api/vendor/<name>/test` endpoint. Raises RuntimeError if Telegram
    creds are missing so callers can surface a useful error.
    """
    import time
    from datetime import UTC, datetime

    from gpuwatch.notify.router import NotificationRequest, Router
    from gpuwatch.notify.telegram import (
        PTBTelegramTransport, TelegramNotifier, TelegramSettings,
    )
    from gpuwatch.secrets import SecretKey, get_secret
    from gpuwatch.settings import load_settings
    from gpuwatch.state.db import open_db
    from gpuwatch.state.repo import Repo

    settings = load_settings()
    tg_token = get_secret(SecretKey.TELEGRAM_BOT_TOKEN)
    tg_chat = get_secret(SecretKey.TELEGRAM_CHAT_ID)
    if not tg_token or not tg_chat:
        raise RuntimeError("Telegram creds missing. Run `gpuwatch setup-secrets`.")

    class _NoopFallback:
        async def send(self, **_):
            return None

    engine = open_db(settings.data_dir / "gpuwatch-test-alert.db", passphrase=None)
    repo = Repo(engine)
    tg = TelegramNotifier(
        TelegramSettings(bot_token=tg_token, chat_id=tg_chat),
        transport=PTBTelegramTransport(tg_token),
    )
    router = Router(primary=tg, fallback=_NoopFallback(), repo=repo)

    now = datetime.now(UTC)
    price_str = f"${price/100:.2f}"
    title = {
        "FE": "NVIDIA GeForce RTX 5090 Founders Edition",
        "AIB": "ASUS TUF Gaming GeForce RTX 5090 OC",
    }.get(tier, "NVIDIA GeForce RTX 5090")
    text = (
        f"[TEST] {vendor} (Tier {tier})\n"
        f"{title}\n"
        f"Price: {price_str}\n"
        f"Seller: {vendor.title()} (first-party)\n"
        f"https://example.com/FAKE-TEST-URL\n\n"
        f"This is a TEST alert. A real drop would look identical -- "
        f"open the link and buy manually."
    )

    t0 = time.monotonic()
    ok = await router.send(NotificationRequest(
        kind="test_alert",
        dedup_key=f"testalert:{vendor}:{now:%Y-%m-%d-%H-%M-%S}",
        text=text,
        bypass_dedup=True,
    ))
    elapsed_ms = int((time.monotonic() - t0) * 1000)
    return ok, elapsed_ms


async def _test_alert_impl(vendor: str, price: int, tier: str) -> None:
    try:
        ok, elapsed_ms = await send_test_alert(vendor=vendor, price=price, tier=tier)
    except RuntimeError as exc:
        click.echo(f"ERROR: {exc}", err=True)
        sys.exit(2)
    click.echo(f"alert sent: {ok}")
    click.echo(f"telegram roundtrip: {elapsed_ms} ms")
    click.echo("Check your phone -- time from command completion to ping is your baseline.")


@cli.command("benchmark")
def benchmark() -> None:
    """Time each enabled vendor's full poll cycle.

    Measures: fetch + parse + verify + match for each enabled vendor
    with product_urls. Lets you see real per-vendor scrape latency.

    You cannot run this while the daemon is running if it uses nodriver
    for any vendor (Chromium profile lock). Stop the daemon first.
    """
    asyncio.run(_benchmark_impl())


async def _benchmark_impl() -> None:
    import time

    from gpuwatch.core.condition_verifier import ConditionSignals, ConditionVerifier
    from gpuwatch.net.browser_fetcher import GpuwatchBrowserFetcher
    from gpuwatch.net.http_cffi import GpuwatchCffiClient
    from gpuwatch.net.nodriver_fetcher import GpuwatchNodriverFetcher
    from gpuwatch.settings import load_settings
    from gpuwatch.vendors.matcher import classify
    from gpuwatch.vendors.registry import get_adapter, register_all_adapters

    settings = load_settings()
    register_all_adapters()

    http = GpuwatchCffiClient(timeout=20.0, max_retries=1, impersonate="chrome120")
    browsers: list = []

    try:
        click.echo(f"{'vendor':<18} {'fetcher':<10} {'fetch':>8} {'parse':>7} {'total':>8}  status")
        click.echo("-" * 75)

        for vname, vcfg in sorted(settings.vendors.items()):
            if not vcfg.enabled or not vcfg.product_urls:
                continue

            if vcfg.fetcher == "playwright":
                bf = GpuwatchBrowserFetcher(
                    vendor=vname, sessions_root=settings.sessions_dir, headless=True,
                )
                browsers.append(bf)
                fetcher = bf
            elif vcfg.fetcher == "nodriver":
                nd = GpuwatchNodriverFetcher(
                    vendor=vname, sessions_root=settings.sessions_dir / "_nodriver",
                    headless=vcfg.nodriver_headless,
                )
                browsers.append(nd)
                fetcher = nd
            else:
                fetcher = http

            cls = get_adapter(vname)
            adapter = cls(product_urls=[vcfg.product_urls[0]], http=fetcher)  # type: ignore[call-arg]

            t0 = time.monotonic()
            try:
                results = await adapter.check_stock()
                t_fetch = time.monotonic() - t0
                t_parse_start = time.monotonic()
                n_matched = 0
                n_passed = 0
                verifier = ConditionVerifier()
                for r in results:
                    sig = ConditionSignals.model_validate(r.signals)
                    vres = verifier.verify(sig)
                    if vres.passed:
                        n_passed += 1
                    m = classify(title=r.title, price_cents=r.price_cents)
                    if m.matches:
                        n_matched += 1
                t_parse = time.monotonic() - t_parse_start
                total = time.monotonic() - t0
                status = f"ok ({len(results)} results, {n_passed} passed verifier, {n_matched} matched)"
            except Exception as exc:  # noqa: BLE001
                total = time.monotonic() - t0
                t_fetch = total
                t_parse = 0
                status = f"ERR: {type(exc).__name__}: {str(exc)[:40]}"

            click.echo(
                f"{vname:<18} {vcfg.fetcher:<10} "
                f"{t_fetch*1000:>7.0f}ms {t_parse*1000:>6.0f}ms {total*1000:>7.0f}ms  {status}"
            )
    finally:
        await http.aclose()
        for b in browsers:
            try:
                await b.aclose()
            except Exception:
                pass


@cli.command("heartbeat")
def heartbeat_cmd() -> None:
    """Send a one-shot 'daemon alive + health' Telegram.

    Can be invoked manually or by an external scheduler (cron / Task
    Scheduler) to confirm gpuwatch is running. Includes:
      - daemon up/down
      - 24h observation count
      - 24h error count per vendor
      - enabled vendor list
    """
    asyncio.run(_heartbeat_impl())


async def _heartbeat_impl() -> None:
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import func, select

    from gpuwatch.notify.router import NotificationRequest, Router
    from gpuwatch.notify.telegram import (
        PTBTelegramTransport, TelegramNotifier, TelegramSettings,
    )
    from gpuwatch.secrets import SecretKey, get_secret
    from gpuwatch.settings import load_settings
    from gpuwatch.state.db import listings_t, notifications_t, observations_t, open_db
    from gpuwatch.state.repo import Repo
    from gpuwatch.web import daemon_ctl

    settings = load_settings()
    tg_token = get_secret(SecretKey.TELEGRAM_BOT_TOKEN)
    tg_chat = get_secret(SecretKey.TELEGRAM_CHAT_ID)
    if not tg_token or not tg_chat:
        click.echo("ERROR: Telegram creds missing.", err=True)
        sys.exit(2)

    engine = open_db(settings.data_dir / "gpuwatch.db", passphrase=None)
    repo = Repo(engine)

    now = datetime.now(UTC)
    window_start = now - timedelta(hours=24)
    with engine.connect() as conn:
        obs_24h = conn.execute(
            select(func.count()).select_from(observations_t)
            .where(observations_t.c.ts >= window_start)
        ).scalar() or 0
        err_24h = conn.execute(
            select(func.count()).select_from(notifications_t)
            .where(notifications_t.c.sent_at >= window_start)
            .where(notifications_t.c.kind == "vendor_error")
        ).scalar() or 0

    enabled = sorted(v for v, c in settings.vendors.items() if c.enabled)
    daemon = daemon_ctl.status()

    text = (
        "[heartbeat] gpuwatch alive\n"
        f"daemon: {'running' if daemon.running else 'STOPPED'}"
        + (f" (pid {daemon.pid}, {daemon.source})" if daemon.running else "")
        + "\n"
        f"24h: {obs_24h} polls, {err_24h} errors\n"
        f"vendors: {', '.join(enabled) if enabled else 'none enabled'}"
    )

    class _NoopFallback:
        async def send(self, **_):
            return None

    tg = TelegramNotifier(
        TelegramSettings(bot_token=tg_token, chat_id=tg_chat),
        transport=PTBTelegramTransport(tg_token),
    )
    router = Router(primary=tg, fallback=_NoopFallback(), repo=repo)
    ok = await router.send(NotificationRequest(
        kind="heartbeat",
        dedup_key=f"heartbeat:{now:%Y-%m-%d-%H}",
        text=text,
        bypass_dedup=True,
    ))
    click.echo(f"heartbeat sent: {ok}")


@cli.command("simulate-instock")
@click.option(
    "--vendor", required=True,
    type=click.Choice(["bestbuy", "newegg", "bhphoto", "microcenter", "msi", "zotac"]),
)
@click.option(
    "--fixture",
    required=False,
    help="Path to a fixture HTML file. Defaults to the vendor's in-stock FE/AIB fixture.",
)
@click.option(
    "--ttl", type=int, default=120,
    help="Seconds to wait for your CONFIRM/CANCEL tap before timing out.",
)
def simulate_instock(vendor: str, fixture: str | None, ttl: int) -> None:
    """Fake an in-stock event, run through verifier -> matcher -> Telegram confirmation.

    Sends you a real Telegram with CONFIRM/CANCEL buttons. Stops
    before any real cart interaction. Useful for verifying the
    notification + confirmation gate work end-to-end without risking
    a real checkout.
    """
    from pathlib import Path as _P
    asyncio.run(_simulate_instock_impl(vendor, fixture, ttl))


async def _simulate_instock_impl(vendor: str, fixture: str | None, ttl: int) -> None:
    from pathlib import Path as _P

    from gpuwatch.core.confirmation import ConfirmationGate
    from gpuwatch.core.confirmation_coordinator import ConfirmationCoordinator
    from gpuwatch.notify.email import EmailNotifier, EmailSettings
    from gpuwatch.notify.router import Router
    from gpuwatch.notify.telegram import (
        PTBTelegramTransport, TelegramNotifier, TelegramSettings,
    )
    from gpuwatch.notify.telegram_bot import TelegramBotListener
    from gpuwatch.secrets import SecretKey, get_secret
    from gpuwatch.settings import load_settings
    from gpuwatch.simulate import simulate_instock_pipeline
    from gpuwatch.state.db import open_db
    from gpuwatch.state.repo import Repo

    default = {
        "bestbuy": "tests/fixtures/bestbuy/in_stock_5090_fe.html",
        "newegg": "tests/fixtures/newegg/in_stock_5090_aib.html",
        "bhphoto": "tests/fixtures/bhphoto/in_stock_5090.html",
        "microcenter": "tests/fixtures/microcenter/in_stock.html",
        "msi": "tests/fixtures/msi/in_stock.html",
        "zotac": "tests/fixtures/zotac/in_stock.html",
    }
    path = _P(fixture) if fixture else _P(default[vendor])
    if not path.exists():
        click.echo(f"ERROR: fixture not found: {path}", err=True)
        sys.exit(2)

    settings = load_settings()
    tg_token = get_secret(SecretKey.TELEGRAM_BOT_TOKEN)
    tg_chat = get_secret(SecretKey.TELEGRAM_CHAT_ID)
    signing_key = get_secret(SecretKey.CONFIRMATION_SIGNING_KEY) or ""
    if not tg_token or not tg_chat or len(signing_key) < 32:
        click.echo("ERROR: Telegram creds or signing key missing.", err=True)
        sys.exit(2)

    engine = open_db(settings.data_dir / "gpuwatch-sim.db", passphrase=None)
    repo = Repo(engine)
    tg = TelegramNotifier(
        TelegramSettings(bot_token=tg_token, chat_id=tg_chat),
        transport=PTBTelegramTransport(tg_token),
    )

    class _NoopFallback:
        async def send(self, *, subject, body, attachment=None):
            return None

    router = Router(primary=tg, fallback=_NoopFallback(), repo=repo)
    gate = ConfirmationGate(signing_key=signing_key)
    coord = ConfirmationCoordinator(gate=gate, router=router)
    listener = TelegramBotListener(
        bot_token=tg_token, coordinator=coord, notifier=tg,
    )

    click.echo(
        f"simulate-instock: {vendor} from {path}\n"
        f"Check your Telegram -- you'll have {ttl}s to tap CONFIRM or CANCEL."
    )
    await listener.start()
    try:
        result = await simulate_instock_pipeline(
            vendor=vendor, repo=repo, router=router, coordinator=coord,
            fixture_html=path, ttl_seconds=ttl,
        )
        click.echo(f"\nResult:")
        click.echo(f"  outcome: {result.outcome}")
        click.echo(f"  rejected_reason: {result.rejected_reason}")
        click.echo(f"  stopped_before_cart_add: {result.stopped_before_cart_add}")
        click.echo(f"  listing_id: {result.listing_id}")
        click.echo(f"  attempt_id: {result.attempt_id}")
    finally:
        await listener.stop()


@cli.command("reset-hold")
@click.option("--attempt-id", type=int, required=True)
@click.option(
    "--confirm-no-duplicate",
    is_flag=True,
    default=False,
    help="Required — acknowledges you've verified no duplicate order exists.",
)
@click.option(
    "--db-path",
    type=click.Path(),
    default=None,
    help="Path to SQLite DB (defaults to settings data_dir).",
)
def reset_hold(attempt_id: int, confirm_no_duplicate: bool, db_path: str | None) -> None:
    """Clear a purchase_attempt stuck in UNKNOWN state."""
    if not confirm_no_duplicate:
        click.echo(
            "ERROR: --confirm-no-duplicate required. "
            "Check your email and vendor order history first.",
            err=True,
        )
        sys.exit(2)

    from datetime import UTC, datetime
    from pathlib import Path as _P

    from gpuwatch.core.types import AttemptState
    from gpuwatch.settings import load_settings
    from gpuwatch.state.db import open_db
    from gpuwatch.state.models import PurchaseAttempt
    from gpuwatch.state.repo import Repo

    if db_path is None:
        settings = load_settings()
        db_path = str(settings.data_dir / "gpuwatch.db")
    engine = open_db(_P(db_path), passphrase=None)
    repo = Repo(engine)
    try:
        orig = repo.get_attempt(attempt_id)
    except KeyError:
        click.echo(f"ERROR: no attempt with id {attempt_id}", err=True)
        sys.exit(2)

    if orig.state is not AttemptState.UNKNOWN:
        click.echo(
            f"ERROR: attempt {attempt_id} is in state {orig.state.value}, "
            f"not UNKNOWN — nothing to reset.",
            err=True,
        )
        sys.exit(2)

    # Insert a NEW row recording the manual clear; preserve original.
    now = datetime.now(UTC)
    new_id = repo.insert_attempt(PurchaseAttempt(
        listing_id=orig.listing_id, vendor=orig.vendor,
        state=AttemptState.ABANDONED,  # from cap-counting perspective: cleared
        started_at=now, last_state_at=now,
        expected_total=orig.expected_total, quantity=orig.quantity,
        failure_reason=f"manual reset of attempt {attempt_id}",
        manual_cleared_at=now,
    ))
    click.echo(
        f"Cleared attempt {attempt_id} via new reset row {new_id}. "
        "24h purchase cap is now unblocked."
    )


@cli.command("setup-secrets")
def setup_secrets_cmd() -> None:
    """Interactive prompt to populate the OS keyring."""
    from gpuwatch.setup_secrets import main as setup_main
    setup_main()


@cli.command("gui")
@click.option("--port", type=int, default=8765, show_default=True)
@click.option("--no-browser", is_flag=True, default=False, help="Don't auto-open browser.")
@click.option(
    "--no-autostart-daemon", is_flag=True, default=False,
    help="Don't auto-start the monitoring daemon alongside the GUI.",
)
def gui(port: int, no_browser: bool, no_autostart_daemon: bool) -> None:
    """Start the local web dashboard at http://localhost:<port>.

    Idempotent: if another gpuwatch GUI is already running or the port
    is held by a stale instance, the old one is killed and this one
    takes over. If the port is held by a non-gpuwatch process, fails
    with an error so you can resolve manually.

    Auto-starts the monitoring daemon if it's not already running. Use
    --no-autostart-daemon to skip that.
    """
    import atexit
    import threading
    import webbrowser

    import uvicorn

    from gpuwatch.web import daemon_ctl
    from gpuwatch.web.app import create_app

    # Take over / auto-pick a port. claim_gui_port returns the one it
    # actually secured -- may differ from the requested port if e.g. WSL
    # is holding the default.
    try:
        port = daemon_ctl.claim_gui_port(port)
    except RuntimeError as exc:
        click.echo(f"ERROR: {exc}", err=True)
        click.echo("Run `gpuwatch stop-all` then retry, or pass --port N.", err=True)
        sys.exit(2)

    if not no_autostart_daemon:
        s = daemon_ctl.status()
        if not s.running:
            click.echo("Starting daemon...")
            s = daemon_ctl.start()
            click.echo(f"  daemon pid: {s.pid}")
        else:
            click.echo(f"Daemon already running (pid {s.pid}, {s.source})")

    daemon_ctl.register_gui_pid()
    atexit.register(daemon_ctl.unregister_gui_pid)

    app = create_app()
    url = f"http://localhost:{port}"
    click.echo(f"gpuwatch dashboard: {url}")
    if not no_browser:
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")


@cli.command("stop-all")
def stop_all() -> None:
    """Kill daemon, GUI, and any orphaned Chromium processes.

    Use when things are wedged and you want a clean slate. Safe to run
    when nothing is actually running (no-op).
    """
    from gpuwatch.web import daemon_ctl
    killed = daemon_ctl.stop_all()
    click.echo(
        f"killed: daemon={killed['daemon']}, gui={killed['gui']}, "
        f"chromium={killed['chromium']}"
    )


@cli.command("status")
def status_cmd() -> None:
    """Show what gpuwatch processes are running."""
    from gpuwatch.web import daemon_ctl
    d = daemon_ctl.status()
    g = daemon_ctl.gui_status()
    click.echo(f"daemon: {'running' if d.running else 'stopped'}"
               + (f" pid={d.pid} source={d.source}" if d.running else ""))
    click.echo(f"gui:    {'running' if g.running else 'stopped'}"
               + (f" pid={g.pid} source={g.source}" if g.running else ""))


@cli.command("config-check")
def config_check() -> None:
    """Audit setup state: config.toml placeholders + keyring + vendor sessions."""
    import tomllib
    from pathlib import Path as _P

    from gpuwatch.secrets import SecretKey, get_secret
    from gpuwatch.settings import Settings
    from gpuwatch.vendors.registry import list_adapters, register_all_adapters

    problems: list[str] = []
    oks: list[str] = []

    # Read env-only settings for paths (no TOML validation).
    env_settings = Settings()

    config_path = env_settings.config_path
    if not config_path.exists():
        click.echo(f"[config.toml] missing: {config_path}", err=True)
        sys.exit(2)
    raw = tomllib.loads(config_path.read_text(encoding="utf-8"))

    ship = raw.get("ship_to", {})
    if not ship:
        problems.append("config.toml [ship_to] section missing")
    else:
        for fname in ("name", "street_number", "zip"):
            v = ship.get(fname)
            if not v or str(v).upper() in {"SET ME", ""}:
                problems.append(f"config.toml ship_to.{fname} not set")
            else:
                oks.append(f"ship_to.{fname}")

    pay = raw.get("payment", {})
    if not pay:
        problems.append("config.toml [payment] section missing")
    else:
        if str(pay.get("card_last4", "")).upper() in {"SET ME", ""}:
            problems.append("config.toml payment.card_last4 not set")
        else:
            oks.append("payment.card_last4")
        if int(pay.get("card_exp_month", 0)) == 0 or int(pay.get("card_exp_year", 0)) == 0:
            problems.append("config.toml payment.card_exp_month/year not set")
        else:
            oks.append("payment.card_exp_{month,year}")
        if str(pay.get("card_brand", "")).upper() in {"SET ME", ""}:
            problems.append("config.toml payment.card_brand not set")
        else:
            oks.append("payment.card_brand")

    vendors = raw.get("vendors", {})
    enabled_list = [k for k, v in vendors.items() if isinstance(v, dict) and v.get("enabled")]
    if not enabled_list:
        problems.append("config.toml: no vendors have enabled=true")
    else:
        oks.append(f"vendors enabled: {', '.join(sorted(enabled_list))}")

    # Keyring.
    keyring_map = {
        "TELEGRAM_BOT_TOKEN": SecretKey.TELEGRAM_BOT_TOKEN,
        "TELEGRAM_CHAT_ID": SecretKey.TELEGRAM_CHAT_ID,
        "SMTP_HOST": SecretKey.SMTP_HOST,
        "SMTP_PORT": SecretKey.SMTP_PORT,
        "SMTP_USER": SecretKey.SMTP_USER,
        "SMTP_PASSWORD": SecretKey.SMTP_PASSWORD,
        "EMAIL_TO": SecretKey.EMAIL_TO,
        "SQLCIPHER_PASSPHRASE": SecretKey.SQLCIPHER_PASSPHRASE,
        "CONFIRMATION_SIGNING_KEY": SecretKey.CONFIRMATION_SIGNING_KEY,
    }
    for name, key in keyring_map.items():
        if get_secret(key):
            oks.append(f"keyring.{name}")
        else:
            problems.append(f"keyring.{name} not set - run `gpuwatch setup-secrets`")

    # Vendor sessions.
    register_all_adapters()
    sessions_root = env_settings.sessions_dir
    for adapter_name in list_adapters():
        if adapter_name not in enabled_list:
            continue
        session_dir = sessions_root / adapter_name
        if not session_dir.exists() or not any(session_dir.iterdir()):
            problems.append(
                f"sessions/{adapter_name}/ empty - run `python scripts/vendor_login.py "
                f"--vendor {adapter_name}`"
            )
        else:
            oks.append(f"sessions/{adapter_name}")

    # Vendor fixtures — check if still placeholders.
    fixture_root = _P("tests/fixtures")
    placeholders = []
    if fixture_root.exists():
        for html in fixture_root.rglob("*.html"):
            try:
                head = html.read_text(encoding="utf-8", errors="ignore")[:200]
                if "TODO: replace" in head or "TODO: paste" in head:
                    placeholders.append(str(html.relative_to(_P("."))).replace("\\", "/"))
            except OSError:
                continue
    if placeholders:
        problems.append(
            f"{len(placeholders)} fixture file(s) still contain TODO placeholders - "
            f"use `python scripts/capture_fixture.py` to replace"
        )

    # Report.
    click.echo(f"\n[ok] {len(oks)} items configured")
    for o in oks:
        click.echo(f"  [ok] {o}")
    click.echo(f"\n[todo] {len(problems)} items remaining")
    for p_ in problems:
        click.echo(f"  [todo] {p_}")
    if placeholders:
        click.echo(f"\nPlaceholder fixtures ({len(placeholders)}):")
        for p_ in placeholders[:5]:
            click.echo(f"  - {p_}")
        if len(placeholders) > 5:
            click.echo(f"  ... and {len(placeholders) - 5} more")

    click.echo()
    if problems:
        click.echo("Not ready to go live. Fix the [todo] items above.")
        sys.exit(1)
    click.echo("All checks pass.")


def main() -> None:
    """Console-script entry point."""
    cli()


if __name__ == "__main__":
    main()
