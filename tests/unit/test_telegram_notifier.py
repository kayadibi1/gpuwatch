from __future__ import annotations

from pathlib import Path

import pytest

from gpuwatch.core.confirmation import ConfirmationGate
from gpuwatch.notify.telegram import (
    ConfirmChoice,
    FakeTelegramTransport,
    TelegramNotifier,
    TelegramSettings,
)


@pytest.fixture
def settings() -> TelegramSettings:
    return TelegramSettings(bot_token="test", chat_id="123")


async def test_send_plain_message(settings: TelegramSettings) -> None:
    t = FakeTelegramTransport()
    n = TelegramNotifier(settings, transport=t)
    await n.send_text("hello")
    assert len(t.sent_messages) == 1
    assert t.sent_messages[0].text == "hello"


async def test_send_with_photo(settings: TelegramSettings, tmp_path: Path) -> None:
    photo = tmp_path / "x.png"
    photo.write_bytes(b"\x89PNG\x0d\x0a\x1a\x0a")
    t = FakeTelegramTransport()
    n = TelegramNotifier(settings, transport=t)
    await n.send_photo(photo=photo, caption="look")
    assert len(t.sent_photos) == 1


async def test_confirmation_prompt_uses_jti_in_callback(
    settings: TelegramSettings,
) -> None:
    gate = ConfirmationGate(signing_key="telegram-test-signing-key-32-chars!")
    token = gate.mint_token(attempt_id=42, ttl_seconds=120)
    t = FakeTelegramTransport()
    n = TelegramNotifier(settings, transport=t)
    await n.send_confirmation_prompt(caption="Ready?", jti=token.jti)
    assert len(t.sent_messages) == 1
    buttons = [b for row in t.sent_messages[0].reply_markup for b in row]
    assert {b.text for b in buttons} == {"CONFIRM", "CANCEL"}
    confirm_btn = next(b for b in buttons if b.text == "CONFIRM")
    assert confirm_btn.callback_data == f"c:{token.jti}"
    cancel_btn = next(b for b in buttons if b.text == "CANCEL")
    assert cancel_btn.callback_data == f"x:{token.jti}"


def test_parse_callback_data(settings: TelegramSettings) -> None:
    n = TelegramNotifier(settings, transport=FakeTelegramTransport())
    choice, jti = n.parse_callback_data("c:abcd1234")
    assert choice is ConfirmChoice.CONFIRM
    assert jti == "abcd1234"
    choice, jti = n.parse_callback_data("x:abcd1234")
    assert choice is ConfirmChoice.CANCEL


def test_parse_callback_data_rejects_malformed(settings: TelegramSettings) -> None:
    n = TelegramNotifier(settings, transport=FakeTelegramTransport())
    with pytest.raises(ValueError):
        n.parse_callback_data("no-prefix")
    with pytest.raises(ValueError):
        n.parse_callback_data("z:jti-with-bad-prefix")


def test_callback_data_fits_in_telegram_limit(
    settings: TelegramSettings,
) -> None:
    # Worst-case jti is a 32-char UUID hex.
    jti = "a" * 32
    assert len(f"c:{jti}".encode("utf-8")) <= 64
