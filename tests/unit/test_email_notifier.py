from __future__ import annotations

import asyncio
from dataclasses import dataclass
from email.message import EmailMessage

import pytest
from aiosmtpd.controller import Controller

from gpuwatch.notify.email import EmailNotifier, EmailSettings


@dataclass
class _Handler:
    received: list[EmailMessage]

    async def handle_DATA(self, server, session, envelope):  # type: ignore[no-untyped-def]
        from email import policy
        from email.parser import BytesParser
        msg = BytesParser(policy=policy.default).parsebytes(envelope.original_content)
        self.received.append(msg)
        return "250 OK"


@pytest.fixture
def smtpd() -> tuple[Controller, _Handler]:
    # Windows aiosmtpd 1.4 bug: Controller with port=0 fails _trigger_server
    # because self.port is never updated to the OS-assigned port. Pre-pick a
    # free port manually.
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    handler = _Handler(received=[])
    ctl = Controller(handler, hostname="127.0.0.1", port=port)
    ctl.start()
    yield ctl, handler
    ctl.stop()


async def test_send_plain_text(smtpd: tuple[Controller, _Handler]) -> None:
    ctl, handler = smtpd
    settings = EmailSettings(
        host=ctl.hostname, port=ctl.port, user="", password="",
        from_addr="gpuwatch@example.com", to_addr="me@example.com",
        use_tls=False, use_starttls=False,
    )
    n = EmailNotifier(settings)
    await n.send(subject="Test", body="hello")
    assert len(handler.received) == 1
    msg = handler.received[0]
    assert msg["Subject"] == "Test"
    assert msg.get_content().strip() == "hello"


async def test_send_with_attachment(smtpd: tuple[Controller, _Handler], tmp_path) -> None:
    ctl, handler = smtpd
    att = tmp_path / "x.png"
    att.write_bytes(b"\x89PNG\x0d\x0a\x1a\x0a")
    settings = EmailSettings(
        host=ctl.hostname, port=ctl.port, user="", password="",
        from_addr="a@x.com", to_addr="b@x.com",
        use_tls=False, use_starttls=False,
    )
    n = EmailNotifier(settings)
    await n.send(subject="S", body="b", attachment=att)
    assert len(handler.received) == 1
