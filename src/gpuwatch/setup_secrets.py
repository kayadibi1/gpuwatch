"""Interactive secrets setup CLI.

Run: `python -m gpuwatch.setup_secrets`
Or:  `gpuwatch setup-secrets`

Prompts for each SecretKey via getpass and stores the value in the OS
keyring. Empty input re-prompts.
"""
from __future__ import annotations

import getpass
import secrets as pysecrets
import sys

from gpuwatch.secrets import SecretKey, get_secret, set_secret

_DESCRIPTIONS = {
    SecretKey.TELEGRAM_BOT_TOKEN: "Telegram bot token from @BotFather",
    SecretKey.TELEGRAM_CHAT_ID: "Your Telegram chat ID (numeric)",
    SecretKey.SMTP_HOST: "SMTP host (e.g. smtp.gmail.com)",
    SecretKey.SMTP_PORT: "SMTP port (e.g. 587)",
    SecretKey.SMTP_USER: "SMTP username",
    SecretKey.SMTP_PASSWORD: "SMTP app password",
    SecretKey.EMAIL_TO: "Destination email address",
    SecretKey.SQLCIPHER_PASSPHRASE: "SQLCipher passphrase (generated if empty)",
    SecretKey.CONFIRMATION_SIGNING_KEY: "Confirmation signing key (generated if empty)",
}


def prompt_and_store(key: SecretKey, description: str) -> None:
    """Prompt for a secret value and store it. Empty → re-prompt."""
    while True:
        value = getpass.getpass(f"{description} [{key.value}]: ").strip()
        if value:
            set_secret(key, value)
            print(f"  stored {key.value}")
            return
        print("  (empty — please enter a value)")


def main() -> None:
    print("gpuwatch secrets setup")
    print("======================")
    print(
        "This walks through every secret gpuwatch needs. Values are stored in "
        "your OS keyring (Windows Credential Manager). Press Ctrl+C to abort.\n"
    )
    for key in SecretKey:
        existing = get_secret(key)
        desc = _DESCRIPTIONS.get(key, key.value)
        if existing:
            ans = input(f"{desc} is already set. Replace? [y/N]: ").strip().lower()
            if ans != "y":
                continue
        if key in (SecretKey.SQLCIPHER_PASSPHRASE, SecretKey.CONFIRMATION_SIGNING_KEY):
            auto = input(f"Auto-generate {key.value}? [Y/n]: ").strip().lower()
            if auto in ("", "y", "yes"):
                generated = pysecrets.token_urlsafe(48)
                set_secret(key, generated)
                print(f"  generated and stored {key.value}")
                continue
        prompt_and_store(key, desc)
    print("\nDone.")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nAborted.", file=sys.stderr)
        sys.exit(1)
