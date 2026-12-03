"""Encrypted operator-owned Discord bot credential access."""

from __future__ import annotations

import os
from pathlib import Path

from orinoco.db import (
    delete_discord_bot_credential,
    get_database_path,
    get_discord_bot_credential,
    save_discord_bot_credential,
)
from orinoco.hosting.credentials import decrypt_client_token, encrypt_client_token


def discord_bot_token_configured(*, database_path: Path | None = None) -> bool:
    """Report credential presence without decrypting or returning the token."""
    record = get_discord_bot_credential(database_path=database_path or get_database_path())
    return record is not None or bool(os.environ.get("DISCORD_TOKEN", "").strip())


def get_discord_bot_token(*, database_path: Path | None = None) -> str:
    """Return the active bot token to the Discord worker only; DB credential takes precedence."""
    record = get_discord_bot_credential(database_path=database_path or get_database_path())
    if record is not None:
        return decrypt_client_token(record["encrypted_token"])
    return os.environ.get("DISCORD_TOKEN", "").strip()


def save_discord_bot_token(token: str, *, updated_by_user_id: int, database_path: Path | None = None) -> None:
    """Encrypt and persist the operator-owned bot token; never persist plaintext."""
    if not isinstance(token, str) or not token.strip() or len(token) > 512:
        raise ValueError("Enter a valid Discord bot token.")
    encrypted = encrypt_client_token(token.strip())
    save_discord_bot_credential(
        encrypted,
        updated_by_user_id=updated_by_user_id,
        database_path=database_path or get_database_path(),
    )


def remove_discord_bot_token(*, database_path: Path | None = None) -> bool:
    """Remove the encrypted token, leaving any legacy environment fallback untouched."""
    return delete_discord_bot_credential(database_path=database_path or get_database_path())
