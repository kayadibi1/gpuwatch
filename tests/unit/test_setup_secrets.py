from __future__ import annotations

import keyring
import pytest

from gpuwatch.secrets import SecretKey, get_secret
from gpuwatch.setup_secrets import prompt_and_store


class _MemoryKeyring(keyring.backend.KeyringBackend):
    priority = 1

    def __init__(self) -> None:
        self._s: dict[tuple[str, str], str] = {}

    def get_password(self, service: str, username: str) -> str | None:
        return self._s.get((service, username))

    def set_password(self, service: str, username: str, password: str) -> None:
        self._s[(service, username)] = password

    def delete_password(self, service: str, username: str) -> None:
        self._s.pop((service, username), None)


@pytest.fixture(autouse=True)
def _mk() -> None:
    keyring.set_keyring(_MemoryKeyring())


def test_prompt_and_store_writes_to_keyring(monkeypatch: pytest.MonkeyPatch) -> None:
    inputs = iter(["my-bot-token"])
    monkeypatch.setattr("getpass.getpass", lambda _prompt: next(inputs))
    prompt_and_store(SecretKey.TELEGRAM_BOT_TOKEN, "Telegram bot token")
    assert get_secret(SecretKey.TELEGRAM_BOT_TOKEN) == "my-bot-token"


def test_prompt_and_store_rejects_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    inputs = iter(["", "real-value"])
    monkeypatch.setattr("getpass.getpass", lambda _prompt: next(inputs))
    prompt_and_store(SecretKey.SMTP_PASSWORD, "SMTP password")
    assert get_secret(SecretKey.SMTP_PASSWORD) == "real-value"
