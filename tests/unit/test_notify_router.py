from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from gpuwatch.notify.email import EmailNotifier, EmailSettings
from gpuwatch.notify.router import NotificationRequest, Router
from gpuwatch.notify.telegram import (
    FakeTelegramTransport,
    TelegramNotifier,
    TelegramSettings,
)
from gpuwatch.state.db import open_db
from gpuwatch.state.repo import Repo


class _FakeEmail:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str]] = []

    async def send(self, *, subject: str, body: str, attachment=None) -> None:
        self.sent.append((subject, body))


class _FailingEmail:
    async def send(self, *, subject: str, body: str, attachment=None) -> None:
        raise RuntimeError("smtp is down")


class _FailingTelegram:
    async def send_text(self, text: str) -> None:
        raise RuntimeError("tg is down")

    async def send_photo(self, *, photo, caption) -> None:
        raise RuntimeError("tg is down")

    async def send_confirmation_prompt(self, *, caption, jti, photo=None) -> None:
        raise RuntimeError("tg is down")


@pytest.fixture
def repo(tmp_path: Path) -> Repo:
    return Repo(open_db(tmp_path / "r.db", passphrase=None))


async def test_primary_telegram_success(repo: Repo) -> None:
    t = FakeTelegramTransport()
    tg = TelegramNotifier(TelegramSettings(bot_token="b", chat_id="c"), transport=t)
    email = _FakeEmail()
    r = Router(primary=tg, fallback=email, repo=repo)
    ok = await r.send(NotificationRequest(
        kind="in_stock", dedup_key="k-1", text="stock!",
    ))
    assert ok
    assert len(t.sent_messages) == 1
    assert email.sent == []


async def test_fallback_to_email_on_telegram_failure(repo: Repo) -> None:
    email = _FakeEmail()
    r = Router(primary=_FailingTelegram(), fallback=email, repo=repo)
    ok = await r.send(NotificationRequest(
        kind="in_stock", dedup_key="k-2", text="body",
        email_subject="Subject",
    ))
    assert ok
    assert len(email.sent) == 1
    assert email.sent[0] == ("Subject", "body")


async def test_both_fail_returns_false(repo: Repo) -> None:
    r = Router(primary=_FailingTelegram(), fallback=_FailingEmail(), repo=repo)
    ok = await r.send(NotificationRequest(
        kind="in_stock", dedup_key="k-3", text="b", email_subject="s",
    ))
    assert not ok


async def test_dedup_prevents_double_send(repo: Repo) -> None:
    t = FakeTelegramTransport()
    tg = TelegramNotifier(TelegramSettings(bot_token="b", chat_id="c"), transport=t)
    r = Router(primary=tg, fallback=_FakeEmail(), repo=repo)
    req = NotificationRequest(kind="in_stock", dedup_key="same", text="x")
    assert await r.send(req)
    assert await r.send(req) is False  # dedup hit
    assert len(t.sent_messages) == 1


async def test_confirmation_bypasses_dedup(repo: Repo) -> None:
    """Confirmation prompts are per-attempt and always sent. Dedup would
    be dangerous here -- we don't want a second checkout attempt to skip
    the confirmation gate because the dedup_key collided."""
    t = FakeTelegramTransport()
    tg = TelegramNotifier(TelegramSettings(bot_token="b", chat_id="c"), transport=t)
    r = Router(primary=tg, fallback=_FakeEmail(), repo=repo)
    req = NotificationRequest(
        kind="confirm_required", dedup_key="attempt-1", text="confirm?",
        confirmation_jti="abc123", bypass_dedup=True,
    )
    assert await r.send(req)
    assert await r.send(req)  # still sends
    assert len(t.sent_messages) == 2
