from __future__ import annotations

import keyring
import pytest

from gpuwatch.secrets import SecretKey, delete_secret, get_secret, set_secret


class _MemoryKeyring(keyring.backend.KeyringBackend):
    priority = 1

    def __init__(self) -> None:
        self._store: dict[tuple[str, str], str] = {}

    def get_password(self, service: str, username: str) -> str | None:
        return self._store.get((service, username))

    def set_password(self, service: str, username: str, password: str) -> None:
        self._store[(service, username)] = password

    def delete_password(self, service: str, username: str) -> None:
        self._store.pop((service, username), None)


@pytest.fixture(autouse=True)
def _memory_keyring() -> None:
    keyring.set_keyring(_MemoryKeyring())


def test_set_and_get_secret_roundtrip() -> None:
    set_secret(SecretKey.TELEGRAM_BOT_TOKEN, "abc123")
    assert get_secret(SecretKey.TELEGRAM_BOT_TOKEN) == "abc123"


def test_missing_secret_returns_none() -> None:
    assert get_secret(SecretKey.SMTP_PASSWORD) is None


def test_delete_secret() -> None:
    set_secret(SecretKey.SQLCIPHER_PASSPHRASE, "pw")
    delete_secret(SecretKey.SQLCIPHER_PASSPHRASE)
    assert get_secret(SecretKey.SQLCIPHER_PASSPHRASE) is None


def test_secret_key_enumerates_all_expected_keys() -> None:
    names = {k.name for k in SecretKey}
    assert "TELEGRAM_BOT_TOKEN" in names
    assert "TELEGRAM_CHAT_ID" in names
    assert "SMTP_PASSWORD" in names
    assert "SQLCIPHER_PASSPHRASE" in names
    assert "CONFIRMATION_SIGNING_KEY" in names
