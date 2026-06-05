"""Windows toast notifier — last-resort local fallback.

Used when both Telegram (primary) and email (fallback) fail. Pops a native
Windows 10/11 toast via plyer. Best-effort: if plyer isn't importable
(non-Windows platform, missing optional deps), ``send()`` logs and returns
without raising so the caller's control flow isn't disturbed.
"""
from __future__ import annotations

from pathlib import Path

import structlog

log = structlog.get_logger(__name__)


class WindowsToastNotifier:
    """Router-compatible last-resort notifier backed by plyer.notification.

    Signature matches the fallback Protocol so Router can call it uniformly.
    Body is truncated to 256 chars (Windows toast body cap).
    """

    def __init__(self, *, app_name: str = "gpuwatch", timeout: int = 10) -> None:
        self._app_name = app_name
        self._timeout = timeout

    async def send(
        self,
        *,
        subject: str,
        body: str,
        attachment: Path | None = None,
    ) -> None:
        # attachment is accepted to satisfy the fallback Protocol but
        # Windows toasts don't support rich attachments from plyer.
        _ = attachment
        try:
            from plyer import notification  # type: ignore[import-not-found]
        except Exception as exc:  # noqa: BLE001
            log.info("toast.plyer_unavailable", error=str(exc))
            return

        try:
            notification.notify(
                title=subject,
                message=(body or "")[:256],
                app_name=self._app_name,
                timeout=self._timeout,
            )
            log.info("toast.sent", subject=subject)
        except Exception as exc:  # noqa: BLE001
            log.warning("toast.failed", error=str(exc))
