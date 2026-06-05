"""Telegram bot listener for inline-button callbacks.

When the Confirmation Gate sends a CONFIRM/CANCEL prompt, the user
taps a button on their phone. Telegram fires a callback to our bot,
which this listener parses and delivers to the ConfirmationCoordinator.

Runs alongside the main daemon scheduler. Uses python-telegram-bot's
Application + updater in long-polling mode (no webhook setup needed).
"""
from __future__ import annotations

import structlog

from gpuwatch.core.confirmation_coordinator import ConfirmationCoordinator
from gpuwatch.notify.telegram import TelegramNotifier

log = structlog.get_logger(__name__)


class TelegramBotListener:
    def __init__(
        self,
        *,
        bot_token: str,
        coordinator: ConfirmationCoordinator,
        notifier: TelegramNotifier,
    ) -> None:
        self._bot_token = bot_token
        self._coordinator = coordinator
        self._notifier = notifier
        self._app = None

    async def start(self) -> None:
        from telegram.ext import Application, CallbackQueryHandler

        self._app = Application.builder().token(self._bot_token).build()
        self._app.add_handler(CallbackQueryHandler(self._on_callback))
        await self._app.initialize()
        await self._app.start()
        assert self._app.updater is not None
        await self._app.updater.start_polling(drop_pending_updates=True)
        log.info("telegram_listener.started")

    async def stop(self) -> None:
        if self._app is None:
            return
        try:
            if self._app.updater is not None and self._app.updater.running:
                await self._app.updater.stop()
            if self._app.running:
                await self._app.stop()
            await self._app.shutdown()
        except Exception as exc:  # noqa: BLE001
            log.warning("telegram_listener.stop_error", error=str(exc))
        log.info("telegram_listener.stopped")

    async def _on_callback(self, update, context) -> None:  # noqa: ANN001
        q = getattr(update, "callback_query", None)
        if q is None or not q.data:
            return
        try:
            choice, jti = self._notifier.parse_callback_data(q.data)
        except ValueError:
            log.warning("telegram_listener.unknown_callback", data=q.data[:40])
            await q.answer()
            return

        self._coordinator.submit_callback(jti=jti, decision=choice.value)
        try:
            await q.answer(text=f"Received: {choice.value}")
        except Exception:
            pass
        # Remove the buttons so they can't be tapped again.
        try:
            if q.message is not None:
                await q.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass
        log.info("telegram_listener.callback",
                 choice=choice.value, jti_prefix=jti[:8])
