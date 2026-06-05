"""Keyring-backed secret management.

All credentials and signing keys used by gpuwatch flow through this module.
Secrets are never stored in files or environment variables — they live only
in the OS keyring (Windows Credential Manager on Windows 11).
"""
from __future__ import annotations

from enum import StrEnum

import keyring

SERVICE_NAME = "gpuwatch"


class SecretKey(StrEnum):
    """Enum of every secret gpuwatch knows how to retrieve.

    Adding a new secret means adding a member here. The `value` is the
    keyring "username" under the "gpuwatch" service.
    """

    # B105 suppressions below: these are keyring usernames, not passwords.
    TELEGRAM_BOT_TOKEN = "telegram_bot_token"  # nosec B105
    TELEGRAM_CHAT_ID = "telegram_chat_id"
    SMTP_HOST = "smtp_host"
    SMTP_PORT = "smtp_port"
    SMTP_USER = "smtp_user"
    SMTP_PASSWORD = "smtp_password"  # nosec B105
    EMAIL_TO = "email_to"
    SQLCIPHER_PASSPHRASE = "sqlcipher_passphrase"  # nosec B105
    CONFIRMATION_SIGNING_KEY = "confirmation_signing_key"


def get_secret(key: SecretKey) -> str | None:
    """Return the secret value for `key`, or None if not set."""
    return keyring.get_password(SERVICE_NAME, key.value)


def set_secret(key: SecretKey, value: str) -> None:
    """Store `value` under `key` in the OS keyring."""
    if not value:
        raise ValueError("refusing to store empty secret")
    keyring.set_password(SERVICE_NAME, key.value, value)


def delete_secret(key: SecretKey) -> None:
    """Remove the keyring entry for `key` if it exists."""
    try:
        keyring.delete_password(SERVICE_NAME, key.value)
    except keyring.errors.PasswordDeleteError:
        pass
