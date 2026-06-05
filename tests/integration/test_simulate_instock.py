from __future__ import annotations

from pathlib import Path

import pytest

from gpuwatch.core.confirmation import ConfirmationGate
from gpuwatch.core.confirmation_coordinator import (
    ConfirmationCoordinator, ConfirmationOutcome,
)
from gpuwatch.notify.router import NotificationRequest, Router
from gpuwatch.notify.telegram import (
    FakeTelegramTransport, TelegramNotifier, TelegramSettings,
)
from gpuwatch.simulate import simulate_instock_pipeline
from gpuwatch.state.db import open_db
from gpuwatch.state.repo import Repo

pytestmark = pytest.mark.integration


class _NoopEmail:
    async def send(self, *, subject, body, attachment=None) -> None:
        return None


async def test_simulate_confirm_path(tmp_path: Path) -> None:
    engine = open_db(tmp_path / "s.db", passphrase=None)
    repo = Repo(engine)
    t = FakeTelegramTransport()
    tg = TelegramNotifier(TelegramSettings(bot_token="b", chat_id="c"), transport=t)
    router = Router(primary=tg, fallback=_NoopEmail(), repo=repo)
    gate = ConfirmationGate(signing_key="sim-test-signing-key-32-characters")
    coord = ConfirmationCoordinator(gate=gate, router=router)

    async def auto_confirm() -> None:
        import asyncio
        await asyncio.sleep(0.02)
        for jti in coord._pending_jtis():
            coord.submit_callback(jti=jti, decision="confirm")

    import asyncio
    confirm_task = asyncio.create_task(auto_confirm())
    result = await simulate_instock_pipeline(
        vendor="bestbuy", repo=repo, router=router, coordinator=coord,
        fixture_html=(Path(__file__).resolve().parents[1] / "fixtures"
                      / "bestbuy" / "in_stock_5090_fe.html"),
        ttl_seconds=2,
    )
    await confirm_task
    assert result.outcome is ConfirmationOutcome.CONFIRMED
    assert result.stopped_before_cart_add is True
    # The telegram prompt should have been sent.
    assert any(
        m.reply_markup is not None and any(
            b.text == "CONFIRM" for row in m.reply_markup for b in row
        )
        for m in t.sent_messages
    )


async def test_simulate_cancel_path(tmp_path: Path) -> None:
    engine = open_db(tmp_path / "s.db", passphrase=None)
    repo = Repo(engine)
    t = FakeTelegramTransport()
    tg = TelegramNotifier(TelegramSettings(bot_token="b", chat_id="c"), transport=t)
    router = Router(primary=tg, fallback=_NoopEmail(), repo=repo)
    gate = ConfirmationGate(signing_key="sim-test-signing-key-32-characters")
    coord = ConfirmationCoordinator(gate=gate, router=router)

    async def auto_cancel() -> None:
        import asyncio
        await asyncio.sleep(0.02)
        for jti in coord._pending_jtis():
            coord.submit_callback(jti=jti, decision="cancel")

    import asyncio
    cancel_task = asyncio.create_task(auto_cancel())
    result = await simulate_instock_pipeline(
        vendor="bestbuy", repo=repo, router=router, coordinator=coord,
        fixture_html=(Path(__file__).resolve().parents[1] / "fixtures"
                      / "bestbuy" / "in_stock_5090_fe.html"),
        ttl_seconds=2,
    )
    await cancel_task
    assert result.outcome is ConfirmationOutcome.CANCELLED
    assert result.stopped_before_cart_add is True


async def test_simulate_rejected_open_box_stops_before_confirmation(tmp_path: Path) -> None:
    engine = open_db(tmp_path / "s.db", passphrase=None)
    repo = Repo(engine)
    t = FakeTelegramTransport()
    tg = TelegramNotifier(TelegramSettings(bot_token="b", chat_id="c"), transport=t)
    router = Router(primary=tg, fallback=_NoopEmail(), repo=repo)
    gate = ConfirmationGate(signing_key="sim-test-signing-key-32-characters")
    coord = ConfirmationCoordinator(gate=gate, router=router)
    result = await simulate_instock_pipeline(
        vendor="bestbuy", repo=repo, router=router, coordinator=coord,
        fixture_html=(Path(__file__).resolve().parents[1] / "fixtures"
                      / "bestbuy" / "open_box_variant.html"),
        ttl_seconds=1,
    )
    assert result.outcome is None
    assert result.rejected_reason is not None
    reason_lc = result.rejected_reason.lower()
    assert (
        "condition" in reason_lc
        or "url" in reason_lc
        or "open_box" in reason_lc
        or "jsonld" in reason_lc
    )
