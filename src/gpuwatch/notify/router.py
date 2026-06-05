"""Notification router: primary channel with fallback + dedup.

- Primary: Telegram
- Fallback: email
- Dedup: `notifications` table unique on (channel, dedup_key).
  `bypass_dedup=True` skips the check; used for confirmation prompts.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol

import structlog

from gpuwatch.state.models import NotificationRow
from gpuwatch.state.repo import Repo

log = structlog.get_logger(__name__)


class _PrimaryLike(Protocol):
    async def send_text(self, text: str) -> None: ...
    async def send_photo(self, *, photo: Path, caption: str) -> None: ...
    async def send_confirmation_prompt(
        self, *, caption: str, jti: str, photo: Path | None = None
    ) -> None: ...


class _FallbackLike(Protocol):
    async def send(
        self, *, subject: str, body: str, attachment: Path | None = None,
    ) -> None: ...


@dataclass(frozen=True, slots=True)
class NotificationRequest:
    kind: str
    dedup_key: str
    text: str
    email_subject: str = "gpuwatch"
    photo: Path | None = None
    confirmation_jti: str | None = None
    bypass_dedup: bool = False


class Router:
    def __init__(
        self,
        *,
        primary: _PrimaryLike,
        fallback: _FallbackLike,
        repo: Repo,
        last_resort: _FallbackLike | None = None,
    ) -> None:
        self._primary = primary
        self._fallback = fallback
        self._repo = repo
        # Optional additional fallback — e.g., Windows toast — fired when
        # both Telegram AND email fail. Never records a notification row;
        # purely local, best-effort user-visible alert.
        self._last_resort = last_resort

    async def send(self, req: NotificationRequest) -> bool:
        # Dedup check (both channels) upfront: if this key was already sent
        # on Telegram, don't fall back to email for the same payload. The
        # notification is considered already-delivered.
        if not req.bypass_dedup and self._dedup_hit(channel="telegram", key=req.dedup_key):
            return False

        sent_telegram = await self._try_primary(req)
        if sent_telegram:
            self._record(req, channel="telegram", delivered=True)
            return True

        sent_email = await self._try_fallback(req)
        self._record(req, channel="telegram", delivered=False)
        self._record(req, channel="email", delivered=sent_email)
        if not sent_email and self._last_resort is not None:
            await self._try_last_resort(req)
        return sent_email

    async def _try_last_resort(self, req: NotificationRequest) -> bool:
        assert self._last_resort is not None
        try:
            await self._last_resort.send(
                subject=req.email_subject, body=req.text, attachment=req.photo,
            )
            log.info("router.last_resort_fired", kind=req.kind)
            return True
        except Exception as exc:  # noqa: BLE001
            log.warning("router.last_resort_failed", kind=req.kind, error=str(exc))
            return False

    async def _try_primary(self, req: NotificationRequest) -> bool:
        try:
            if req.confirmation_jti is not None:
                await self._primary.send_confirmation_prompt(
                    caption=req.text, jti=req.confirmation_jti, photo=req.photo,
                )
            elif req.photo is not None:
                await self._primary.send_photo(photo=req.photo, caption=req.text)
            else:
                await self._primary.send_text(req.text)
            return True
        except Exception as exc:  # noqa: BLE001
            log.warning("router.telegram_failed", kind=req.kind, error=str(exc))
            return False

    async def _try_fallback(self, req: NotificationRequest) -> bool:
        if not req.bypass_dedup and self._dedup_hit(channel="email", key=req.dedup_key):
            return False
        try:
            await self._fallback.send(
                subject=req.email_subject, body=req.text, attachment=req.photo,
            )
            return True
        except Exception as exc:  # noqa: BLE001
            log.warning("router.email_failed", kind=req.kind, error=str(exc))
            return False

    def _dedup_hit(self, *, channel: str, key: str) -> bool:
        # Try to record a "probe" -- if insert succeeds, there's no dedup.
        # But we don't want to actually record a fake notification, so we
        # use a simpler approach: query for existing.
        from sqlalchemy import select

        from gpuwatch.state.db import notifications_t
        engine = self._repo._engine  # noqa: SLF001 - intentional access
        with engine.connect() as conn:
            row = conn.execute(
                select(notifications_t.c.id).where(
                    (notifications_t.c.channel == channel)
                    & (notifications_t.c.dedup_key == key)
                )
            ).first()
        return row is not None

    def _record(self, req: NotificationRequest, *, channel: str, delivered: bool) -> None:
        if req.bypass_dedup:
            return  # don't record -- dedup skipping means row would collide on retry
        payload_hash = hashlib.sha256(req.text.encode("utf-8")).hexdigest()[:32]
        self._repo.record_notification(
            NotificationRow(
                channel=channel, kind=req.kind, dedup_key=req.dedup_key,
                sent_at=datetime.now(UTC), payload_hash=payload_hash,
                delivered=delivered,
            )
        )
