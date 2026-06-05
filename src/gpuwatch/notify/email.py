"""SMTP email fallback notifier.

Uses aiosmtplib for async send. TLS / STARTTLS are configurable; in
production the app password comes from the keyring.
"""
from __future__ import annotations

from dataclasses import dataclass
from email.message import EmailMessage
from pathlib import Path

import aiosmtplib
import structlog

log = structlog.get_logger(__name__)


@dataclass(frozen=True, slots=True)
class EmailSettings:
    host: str
    port: int
    user: str
    password: str
    from_addr: str
    to_addr: str
    use_tls: bool = False        # direct-TLS (usually port 465)
    use_starttls: bool = True    # STARTTLS (usually port 587)


class EmailNotifier:
    def __init__(self, settings: EmailSettings) -> None:
        self._s = settings

    async def send(
        self,
        *,
        subject: str,
        body: str,
        attachment: Path | None = None,
    ) -> None:
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = self._s.from_addr
        msg["To"] = self._s.to_addr
        msg.set_content(body)

        if attachment is not None and attachment.exists():
            import mimetypes
            ctype, encoding = mimetypes.guess_type(str(attachment))
            maintype, _, subtype = (ctype or "application/octet-stream").partition("/")
            msg.add_attachment(
                attachment.read_bytes(),
                maintype=maintype,
                subtype=subtype,
                filename=attachment.name,
            )

        try:
            await aiosmtplib.send(
                msg,
                hostname=self._s.host,
                port=self._s.port,
                username=self._s.user or None,
                password=self._s.password or None,
                use_tls=self._s.use_tls,
                start_tls=self._s.use_starttls,
            )
        except Exception as exc:  # noqa: BLE001
            log.warning("email.send_failed", error=str(exc))
            raise
