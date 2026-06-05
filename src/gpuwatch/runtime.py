"""Production runtime — the `gpuwatch run` daemon.

Composes everything the individual phase modules built into a running
process: config + secrets + DB + scheduler + detection loop + notifier.

Phase 4 checkout is NOT wired into the daemon yet — vendor adapters still
have TODO: USER blocks for cart/place-order flows. When those are filled
in per-vendor, we can subscribe an InStockEvent handler that invokes
CheckoutOrchestrator. For now, the daemon is notification-only: detects
in-stock matches and Telegrams the user, who buys manually.
"""
from __future__ import annotations

import asyncio
import json
import random
import signal
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

import structlog

from gpuwatch.core.condition_verifier import ConditionSignals, ConditionVerifier
from gpuwatch.core.confirmation import ConfirmationGate
from gpuwatch.core.confirmation_coordinator import ConfirmationCoordinator
from gpuwatch.core.logging import configure_logging
from gpuwatch.core.types import Condition
from gpuwatch.net.browser_fetcher import GpuwatchBrowserFetcher
from gpuwatch.net.http import GpuwatchHttpClient
from gpuwatch.net.http_cffi import GpuwatchCffiClient
from gpuwatch.net.nodriver_fetcher import GpuwatchNodriverFetcher
from gpuwatch.notify.email import EmailNotifier, EmailSettings
from gpuwatch.notify.router import NotificationRequest, Router
from gpuwatch.notify.telegram import (
    PTBTelegramTransport,
    TelegramNotifier,
    TelegramSettings,
)
from gpuwatch.notify.telegram_bot import TelegramBotListener
from gpuwatch.notify.toast import WindowsToastNotifier
from gpuwatch.scheduler.runner import DetectionRunner
from gpuwatch.secrets import SecretKey, get_secret
from gpuwatch.settings import Settings, load_settings
from gpuwatch.state.db import open_db
from gpuwatch.state.models import Listing, Observation
from gpuwatch.state.repo import Repo
from gpuwatch.vendors.base import CheckResult, VendorAdapter
from gpuwatch.vendors.matcher import classify
from gpuwatch.vendors.registry import get_adapter, register_all_adapters

log = structlog.get_logger(__name__)


class _NoopFallback:
    """Placeholder when email is unconfigured — router expects a fallback."""

    async def send(self, *, subject: str, body: str, attachment: Path | None = None) -> None:
        log.info("email.noop", subject=subject)


def _build_email(settings: Settings) -> EmailNotifier | _NoopFallback:
    host = get_secret(SecretKey.SMTP_HOST)
    port = get_secret(SecretKey.SMTP_PORT)
    user = get_secret(SecretKey.SMTP_USER)
    pw = get_secret(SecretKey.SMTP_PASSWORD)
    to = get_secret(SecretKey.EMAIL_TO)
    if not all([host, port, user, pw, to]):
        log.info("email.unconfigured")
        return _NoopFallback()
    return EmailNotifier(EmailSettings(
        host=host, port=int(port), user=user, password=pw,
        from_addr=user, to_addr=to,
    ))


def _build_adapter(vendor: str, urls: list[str], fetcher) -> VendorAdapter:
    """fetcher is duck-typed: anything with async get(url) returning an
    object with .text works (GpuwatchCffiClient, GpuwatchBrowserFetcher)."""
    cls = get_adapter(vendor)
    return cls(product_urls=urls, http=fetcher)  # type: ignore[call-arg]


def _make_detection_job(
    *,
    vendor: str,
    adapter: VendorAdapter,
    repo: Repo,
    router: Router,
    verifier: ConditionVerifier,
    mode: Literal["new", "openbox"] = "new",
    skip_double_check: bool = False,
    near_miss_alerts: bool = False,
):
    async def _job() -> None:
        started = datetime.now(UTC)
        log.info("poll.start", vendor=vendor, mode=mode)
        try:
            results = await adapter.check_stock()
        except Exception as exc:  # noqa: BLE001
            log.warning("poll.check_failed", vendor=vendor, mode=mode, error=str(exc))
            await router.send(NotificationRequest(
                kind="vendor_error",
                dedup_key=f"err:{vendor}:{mode}:{started:%Y-%m-%d-%H}",
                text=f"{vendor} ({mode}) error: {exc}",
            ))
            return

        for r in results:
            await _process_candidate(
                vendor=vendor, adapter=adapter, repo=repo, router=router,
                verifier=verifier, candidate=r, mode=mode,
                skip_double_check=skip_double_check,
                near_miss_alerts=near_miss_alerts,
            )
        log.info("poll.done", vendor=vendor, mode=mode, n_results=len(results))

    return _job


async def _process_candidate(
    *,
    vendor: str,
    adapter: VendorAdapter,
    repo: Repo,
    router: Router,
    verifier: ConditionVerifier,
    candidate: CheckResult,
    mode: Literal["new", "openbox"] = "new",
    skip_double_check: bool = False,
    near_miss_alerts: bool = False,
) -> None:
    sig = ConditionSignals.model_validate(candidate.signals)
    vres = verifier.verify(sig, mode=mode)
    match = classify(
        title=candidate.title, price_cents=candidate.price_cents, mode=mode,
    )

    now = datetime.now(UTC)
    listing_id = repo.upsert_listing(Listing(
        vendor=vendor, vendor_sku=candidate.vendor_sku, url=candidate.url,
        title=candidate.title, brand=match.brand, model=None,
        match_tier=int(match.tier) if match.tier else 0,
        first_seen=now, last_seen=now,
    ))
    repo.record_observation(Observation(
        listing_id=listing_id, ts=now,
        price_cents=candidate.price_cents, in_stock=candidate.in_stock,
        condition=vres.condition,
        seller_raw=str(candidate.signals.get("sold_by") or ""),
        signals_json=json.dumps(dict(candidate.signals), default=str)[:4000],
        parse_method="json-ld+dom",
    ))

    # Not in stock: nothing to notify.
    if not candidate.in_stock:
        return

    dedup_prefix = "openbox" if mode == "openbox" else "stock"
    notify_prefix = "[OPEN BOX]" if mode == "openbox" else "[IN STOCK]"
    cond_dedup_prefix = "openboxcond" if mode == "openbox" else "cond"
    match_dedup_prefix = "openboxmatch" if mode == "openbox" else "match"

    # In stock but condition fails -- near-miss.
    if not vres.passed:
        if near_miss_alerts and vres.condition not in (
            Condition.NEW_FIRST_PARTY, Condition.UNKNOWN,
        ):
            await router.send(NotificationRequest(
                kind="near_miss_condition",
                dedup_key=f"{cond_dedup_prefix}:{vendor}:{candidate.vendor_sku}:{now:%Y-%m-%d}",
                text=(
                    f"{vendor} near-miss (condition): {candidate.title}\n"
                    f"-> {vres.condition.value}: {vres.reject_reason}\n"
                    f"{candidate.url}"
                ),
            ))
        return

    # Passes verifier but no match (price over cap, wrong SKU, etc.).
    if not match.matches:
        if near_miss_alerts:
            await router.send(NotificationRequest(
                kind="near_miss_match",
                dedup_key=f"{match_dedup_prefix}:{vendor}:{candidate.vendor_sku}:{now:%Y-%m-%d}",
                text=(
                    f"{vendor} near-miss (filter): {candidate.title}\n"
                    f"@ ${(candidate.price_cents or 0)/100:.2f} -> {match.reason}\n"
                    f"{candidate.url}"
                ),
            ))
        return

    # Double-check rule: wait 3-5s and re-query; both checks must agree.
    # Can be opted out per vendor (skip_double_check=True in config) for
    # trusted vendors where flash-in-pan false positives are essentially
    # never observed; trades 4-5s of latency for a small false-positive risk.
    if not skip_double_check:
        await asyncio.sleep(random.uniform(3.0, 5.0))  # nosec B311
        try:
            second = await adapter.check_stock()
        except Exception as exc:  # noqa: BLE001
            log.warning("double_check.failed", vendor=vendor, mode=mode, error=str(exc))
            return
        still = [
            x for x in second
            if x.vendor_sku == candidate.vendor_sku
            and x.in_stock
            and (x.price_cents or 0) <= ((candidate.price_cents or 0) + 100)
        ]
        if not still:
            log.info("double_check.flake", vendor=vendor, mode=mode, sku=candidate.vendor_sku)
            return
    else:
        log.info("double_check.skipped", vendor=vendor, mode=mode, sku=candidate.vendor_sku)

    price_str = f"${(candidate.price_cents or 0)/100:.2f}"
    tier_str = match.tier.name if match.tier else "?"
    await router.send(NotificationRequest(
        kind="in_stock",
        dedup_key=f"{dedup_prefix}:{vendor}:{candidate.vendor_sku}:{now:%Y-%m-%d-%H}",
        text=(
            f"{notify_prefix} {vendor} (Tier {tier_str})\n"
            f"{candidate.title}\n"
            f"Price: {price_str}\n"
            f"Seller: {candidate.signals.get('sold_by')}\n"
            f"{candidate.url}\n\n"
            f"Open and buy NOW."
        ),
        email_subject=f"gpuwatch: {notify_prefix} ({vendor})",
    ))


async def run_daemon(*, dry_run: bool) -> None:
    settings = load_settings()
    configure_logging(level=settings.log_level, logs_dir=settings.logs_dir)

    tg_token = get_secret(SecretKey.TELEGRAM_BOT_TOKEN)
    tg_chat = get_secret(SecretKey.TELEGRAM_CHAT_ID)
    if not tg_token or not tg_chat:
        log.error("runtime.telegram_missing")
        print("ERROR: Telegram credentials missing. Run `gpuwatch setup-secrets`.", file=sys.stderr)
        sys.exit(2)

    # Enabled vendors with product URLs (new) and/or openbox URLs.
    register_all_adapters()
    enabled_with_urls = {
        name: list(cfg.product_urls)
        for name, cfg in settings.vendors.items()
        if cfg.enabled and cfg.product_urls
    }
    enabled_openbox = {
        name: list(cfg.openbox_urls)
        for name, cfg in settings.vendors.items()
        if cfg.enabled and cfg.openbox_urls
    }
    if not enabled_with_urls and not enabled_openbox:
        log.error("runtime.no_enabled_vendors")
        print(
            "ERROR: no enabled vendors have product_urls or openbox_urls configured.\n"
            "Edit config.toml or run `gpuwatch config-check`.",
            file=sys.stderr,
        )
        sys.exit(2)

    # Wiring.
    engine = open_db(settings.data_dir / "gpuwatch.db", passphrase=None)
    repo = Repo(engine)
    # Shared HTTP fetcher for vendors using fetcher="http". curl_cffi
    # impersonates real Chrome TLS fingerprints to get past Cloudflare/
    # Akamai on vendors whose static HTML is usable.
    http = GpuwatchCffiClient(timeout=20.0, max_retries=3, impersonate="chrome120")

    # Per-vendor Playwright fetchers for fetcher="playwright" vendors.
    # Each owns its own Chromium context backed by sessions/<vendor>/.
    browser_fetchers: dict[str, GpuwatchBrowserFetcher] = {}
    # Per-vendor nodriver fetchers for fetcher="nodriver" vendors.
    nodriver_fetchers: dict[str, GpuwatchNodriverFetcher] = {}
    tg = TelegramNotifier(
        TelegramSettings(bot_token=tg_token, chat_id=tg_chat),
        transport=PTBTelegramTransport(tg_token),
    )
    email = _build_email(settings)
    toast = WindowsToastNotifier()
    router = Router(primary=tg, fallback=email, repo=repo, last_resort=toast)
    verifier = ConditionVerifier()

    # Confirmation gate + coordinator + Telegram listener. The listener
    # runs alongside the scheduler: when the user taps CONFIRM/CANCEL on
    # an inline keyboard message from the bot, it routes the jti back
    # into the coordinator so any awaiting prompt_and_wait() resolves.
    signing_key = get_secret(SecretKey.CONFIRMATION_SIGNING_KEY) or ""
    if len(signing_key) < 32:
        print("ERROR: CONFIRMATION_SIGNING_KEY missing or too short.", file=sys.stderr)
        sys.exit(2)
    confirmation_gate = ConfirmationGate(signing_key=signing_key)
    coordinator = ConfirmationCoordinator(gate=confirmation_gate, router=router)
    listener = TelegramBotListener(
        bot_token=tg_token, coordinator=coordinator, notifier=tg,
    )

    scheduler = DetectionRunner(
        min_s=settings.scheduler.min_poll_seconds,
        max_s=settings.scheduler.max_poll_seconds,
        absolute_min_s=settings.scheduler.absolute_min_seconds,
    )
    # Build each vendor's fetcher once, then register detection jobs for
    # product_urls (mode="new") and/or openbox_urls (mode="openbox"). Each
    # mode runs in its own scheduler slot with its own adapter instance so
    # the two URL sets don't clobber each other's state.
    all_vendor_names = set(enabled_with_urls) | set(enabled_openbox)
    for vendor_name in all_vendor_names:
        vcfg = settings.vendors[vendor_name]
        if vcfg.fetcher == "playwright":
            bf = GpuwatchBrowserFetcher(
                vendor=vendor_name,
                sessions_root=settings.sessions_dir,
                headless=True,
            )
            browser_fetchers[vendor_name] = bf
            fetcher = bf
        elif vcfg.fetcher == "nodriver":
            nd = GpuwatchNodriverFetcher(
                vendor=vendor_name,
                sessions_root=settings.sessions_dir / "_nodriver",
                headless=vcfg.nodriver_headless,
            )
            nodriver_fetchers[vendor_name] = nd
            fetcher = nd
        else:
            fetcher = http

        skip_dc = vcfg.skip_double_check
        nm_alerts = settings.notifications.near_miss_alerts
        new_urls = enabled_with_urls.get(vendor_name, [])
        if new_urls:
            adapter = _build_adapter(vendor_name, new_urls, fetcher)
            scheduler.add_vendor_job(
                vendor_name,
                _make_detection_job(
                    vendor=vendor_name, adapter=adapter, repo=repo,
                    router=router, verifier=verifier, mode="new",
                    skip_double_check=skip_dc,
                    near_miss_alerts=nm_alerts,
                ),
            )

        ob_urls = enabled_openbox.get(vendor_name, [])
        if ob_urls:
            ob_adapter = _build_adapter(vendor_name, ob_urls, fetcher)
            scheduler.add_vendor_job(
                f"{vendor_name}:openbox",
                _make_detection_job(
                    vendor=vendor_name, adapter=ob_adapter, repo=repo,
                    router=router, verifier=verifier, mode="openbox",
                    skip_double_check=skip_dc,
                    near_miss_alerts=nm_alerts,
                ),
            )
    await scheduler.start()
    await listener.start()

    await router.send(NotificationRequest(
        kind="daemon_start",
        dedup_key=f"start:{datetime.now(UTC):%Y-%m-%d-%H}",
        text=(
            f"[gpuwatch] started (dry_run={dry_run})\n"
            f"Monitoring {len(all_vendor_names)} vendors: "
            f"{', '.join(sorted(all_vendor_names))}\n"
            f"Openbox vendors: "
            f"{', '.join(sorted(enabled_openbox)) or '(none)'}\n"
            f"Poll interval: {settings.scheduler.min_poll_seconds}-"
            f"{settings.scheduler.max_poll_seconds}s per vendor."
        ),
        bypass_dedup=True,
    ))

    # Run until SIGINT/SIGTERM. Windows doesn't support loop.add_signal_handler,
    # so we fall back to catching KeyboardInterrupt at the asyncio.run level.
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (getattr(signal, "SIGINT", None), getattr(signal, "SIGTERM", None)):
        if sig is None:
            continue
        try:
            loop.add_signal_handler(sig, stop.set)
        except NotImplementedError:
            pass  # Windows: handled via KeyboardInterrupt propagation

    try:
        await stop.wait()
    except (KeyboardInterrupt, asyncio.CancelledError):
        pass
    finally:
        log.info("runtime.shutdown")
        await scheduler.shutdown()
        await listener.stop()
        await http.aclose()
        for bf in browser_fetchers.values():
            await bf.aclose()
        for nd in nodriver_fetchers.values():
            await nd.aclose()
        await router.send(NotificationRequest(
            kind="daemon_stop",
            dedup_key=f"stop:{datetime.now(UTC):%Y-%m-%d-%H-%M}",
            text="[gpuwatch] stopped",
            bypass_dedup=True,
        ))
