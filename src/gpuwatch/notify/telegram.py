"""Telegram notifier with pluggable transport.

Production path: `PTBTelegramTransport` using `python-telegram-bot`.
Test path: `FakeTelegramTransport` records sent messages + photos,
dispatches simulated button clicks.

Callback-data design: Telegram enforces <= 64 bytes on callback_data.
We use a 2-byte prefix (`c:` confirm / `x:` cancel) plus the 32-char
token jti (UUID4 hex). The full signed token is stored in the DB's
`confirmation_tokens` table -- the jti is an opaque reference into it.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Protocol

import structlog

log = structlog.get_logger(__name__)


class ConfirmChoice(StrEnum):
    CONFIRM = "confirm"
    CANCEL = "cancel"


_PREFIX_CONFIRM = "c:"
_PREFIX_CANCEL = "x:"


@dataclass(frozen=True, slots=True)
class TelegramSettings:
    bot_token: str
    chat_id: str


# -- Message/photo DTOs shared between transports -------------------------

@dataclass(frozen=True, slots=True)
class InlineButton:
    text: str
    callback_data: str


@dataclass(frozen=True, slots=True)
class SentMessage:
    text: str
    reply_markup: list[list[InlineButton]] | None = None


@dataclass(frozen=True, slots=True)
class SentPhoto:
    photo_path: Path
    caption: str
    reply_markup: list[list[InlineButton]] | None = None


# -- Transport protocol ----------------------------------------------------

class TelegramTransport(Protocol):
    async def send_message(
        self,
        *,
        chat_id: str,
        text: str,
        reply_markup: list[list[InlineButton]] | None = None,
    ) -> None: ...

    async def send_photo(
        self,
        *,
        chat_id: str,
        photo_path: Path,
        caption: str,
        reply_markup: list[list[InlineButton]] | None = None,
    ) -> None: ...


@dataclass
class FakeTelegramTransport:
    """Test double. Records sent messages/photos; does nothing else."""

    sent_messages: list[SentMessage] = field(default_factory=list)
    sent_photos: list[SentPhoto] = field(default_factory=list)

    async def send_message(
        self,
        *,
        chat_id: str,
        text: str,
        reply_markup: list[list[InlineButton]] | None = None,
    ) -> None:
        self.sent_messages.append(SentMessage(text=text, reply_markup=reply_markup))

    async def send_photo(
        self,
        *,
        chat_id: str,
        photo_path: Path,
        caption: str,
        reply_markup: list[list[InlineButton]] | None = None,
    ) -> None:
        self.sent_photos.append(
            SentPhoto(photo_path=photo_path, caption=caption, reply_markup=reply_markup)
        )


class PTBTelegramTransport:
    """Real-world transport backed by python-telegram-bot."""

    def __init__(self, bot_token: str) -> None:
        # Import lazily so tests don't need PTB on the path.
        from telegram import Bot
        self._bot = Bot(token=bot_token)

    async def send_message(
        self,
        *,
        chat_id: str,
        text: str,
        reply_markup: list[list[InlineButton]] | None = None,
    ) -> None:
        from telegram import InlineKeyboardButton, InlineKeyboardMarkup
        markup = None
        if reply_markup is not None:
            markup = InlineKeyboardMarkup(
                [
                    [InlineKeyboardButton(b.text, callback_data=b.callback_data) for b in row]
                    for row in reply_markup
                ]
            )
        await self._bot.send_message(chat_id=chat_id, text=text, reply_markup=markup)

    async def send_photo(
        self,
        *,
        chat_id: str,
        photo_path: Path,
        caption: str,
        reply_markup: list[list[InlineButton]] | None = None,
    ) -> None:
        from telegram import InlineKeyboardButton, InlineKeyboardMarkup
        markup = None
        if reply_markup is not None:
            markup = InlineKeyboardMarkup(
                [
                    [InlineKeyboardButton(b.text, callback_data=b.callback_data) for b in row]
                    for row in reply_markup
                ]
            )
        with photo_path.open("rb") as fh:
            await self._bot.send_photo(
                chat_id=chat_id, photo=fh, caption=caption, reply_markup=markup,
            )


# -- Notifier --------------------------------------------------------------

class TelegramNotifier:
    def __init__(self, settings: TelegramSettings, transport: TelegramTransport) -> None:
        self._s = settings
        self._t = transport

    async def send_text(self, text: str) -> None:
        await self._t.send_message(chat_id=self._s.chat_id, text=text)

    async def send_photo(self, *, photo: Path, caption: str) -> None:
        await self._t.send_photo(
            chat_id=self._s.chat_id, photo_path=photo, caption=caption,
        )

    async def send_confirmation_prompt(
        self,
        *,
        caption: str,
        jti: str,
        photo: Path | None = None,
    ) -> None:
        markup = [[
            InlineButton(text="CONFIRM", callback_data=f"{_PREFIX_CONFIRM}{jti}"),
            InlineButton(text="CANCEL", callback_data=f"{_PREFIX_CANCEL}{jti}"),
        ]]
        if photo is not None:
            await self._t.send_photo(
                chat_id=self._s.chat_id, photo_path=photo,
                caption=caption, reply_markup=markup,
            )
        else:
            await self._t.send_message(
                chat_id=self._s.chat_id, text=caption, reply_markup=markup,
            )

    @staticmethod
    def parse_callback_data(data: str) -> tuple[ConfirmChoice, str]:
        if data.startswith(_PREFIX_CONFIRM):
            return ConfirmChoice.CONFIRM, data[len(_PREFIX_CONFIRM):]
        if data.startswith(_PREFIX_CANCEL):
            return ConfirmChoice.CANCEL, data[len(_PREFIX_CANCEL):]
        raise ValueError(f"unknown callback_data prefix: {data!r}")
