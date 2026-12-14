"""Encrypted operator-owned integration credentials.

The persistent master encryption key remains a deployment secret. Individual
integration credentials are encrypted with that key before entering SQLite.
"""
from __future__ import annotations

import base64
import binascii
import os
from pathlib import Path

from orinoco.db import (
    delete_operator_credential,
    get_database_path,
    get_operator_credential,
    get_operator_credentials,
    save_operator_credentials,
)
from orinoco.hosting.credentials import decrypt_client_token, encrypt_client_token

CREDENTIAL_NAMES = frozenset({
    "backup_key",
    "backup_s3_access_key_id",
    "backup_s3_secret_access_key",
    "pastebin_api_key",
    "whmcs_api_identifier",
    "whmcs_api_secret",
    "pterodactyl_application_api_key",
})

def _usable_credential_value(name: str, value: str) -> bool:
    """Check presence and provider-specific key type without exposing secret material."""
    if not isinstance(value, str) or not value:
        return False
    if name == "pterodactyl_application_api_key":
        return value.startswith("ptla_") and len(value) <= 512
    return True


ENVIRONMENT_FALLBACKS = {
    "backup_key": "ORINOCO_BACKUP_KEY",
    "backup_s3_access_key_id": "ORINOCO_BACKUP_S3_ACCESS_KEY_ID",
    "backup_s3_secret_access_key": "ORINOCO_BACKUP_S3_SECRET_ACCESS_KEY",
    "pastebin_api_key": "PASTEBIN_API_KEY",
    "whmcs_api_identifier": "ORINOCO_WHMCS_API_IDENTIFIER",
    "whmcs_api_secret": "ORINOCO_WHMCS_API_SECRET",
    "pterodactyl_application_api_key": "ORINOCO_PTERODACTYL_APPLICATION_API_KEY",
}


def get_operator_secret(name: str, *, database_path: Path | None = None) -> str:
    """Return a stored secret, falling back to its legacy environment variable."""
    if name not in CREDENTIAL_NAMES:
        raise ValueError("Unknown operator credential.")
    record = get_operator_credential(name, database_path=database_path or get_database_path())
    if record is not None:
        return decrypt_client_token(record["encrypted_value"])
    return os.environ.get(ENVIRONMENT_FALLBACKS[name], "").strip()


def operator_secret_configured(name: str, *, database_path: Path | None = None) -> bool:
    """Report whether a secret is usable without returning its value."""
    if name not in CREDENTIAL_NAMES:
        raise ValueError("Unknown operator credential.")
    try:
        return _usable_credential_value(name, get_operator_secret(name, database_path=database_path))
    except RuntimeError:
        # A stored ciphertext with a missing/invalid master key is present but
        # unusable; never report it as configured or fall back around it.
        return False


def operator_secrets_configured(
    names: tuple[str, ...] | list[str],
    *,
    database_path: Path | None = None,
) -> dict[str, bool]:
    """Check a bounded set of operator credentials with one database read."""
    requested = tuple(dict.fromkeys(names))
    if any(name not in CREDENTIAL_NAMES for name in requested):
        raise ValueError("Unknown operator credential.")
    records = get_operator_credentials(requested, database_path=database_path or get_database_path())
    configured: dict[str, bool] = {}
    for name in requested:
        record = records.get(name)
        if record is None:
            configured[name] = _usable_credential_value(name, os.environ.get(ENVIRONMENT_FALLBACKS[name], "").strip())
            continue
        try:
            configured[name] = _usable_credential_value(name, decrypt_client_token(record["encrypted_value"]))
        except RuntimeError:
            configured[name] = False
    return configured


def save_operator_secrets(
    values: dict[str, str],
    *,
    updated_by_user_id: int,
    database_path: Path | None = None,
) -> None:
    """Encrypt and atomically persist a batch of allowlisted credentials."""
    if not isinstance(values, dict) or not values:
        raise ValueError("Enter at least one credential to save.")
    encrypted: dict[str, str] = {}
    for name, value in values.items():
        if name not in CREDENTIAL_NAMES:
            raise ValueError("Unknown operator credential.")
        if not isinstance(value, str) or not value.strip() or len(value) > 512:
            raise ValueError("Enter a valid credential value (1–512 characters).")
        normalized = value.strip()
        if name == "pterodactyl_application_api_key" and not normalized.startswith("ptla_"):
            raise ValueError("The Pterodactyl administrator credential must be an Application API key beginning with ptla_.")
        if name == "backup_key":
            try:
                decoded = base64.b64decode(normalized.encode("ascii"), altchars=b"-_", validate=True)
            except (binascii.Error, UnicodeEncodeError, ValueError) as exc:
                raise ValueError("The backup encryption key must be a valid URL-safe base64 key.") from exc
            if len(decoded) != 32:
                raise ValueError("The backup encryption key must decode to exactly 32 bytes.")
        encrypted[name] = encrypt_client_token(normalized)
    save_operator_credentials(
        encrypted,
        updated_by_user_id=updated_by_user_id,
        database_path=database_path or get_database_path(),
    )


def save_operator_secret(
    name: str,
    value: str,
    *,
    updated_by_user_id: int,
    database_path: Path | None = None,
) -> None:
    """Encrypt and persist one allowlisted operator credential."""
    save_operator_secrets(
        {name: value},
        updated_by_user_id=updated_by_user_id,
        database_path=database_path,
    )


def remove_operator_secret(name: str, *, database_path: Path | None = None) -> bool:
    """Remove the saved credential; any legacy environment fallback remains."""
    if name not in CREDENTIAL_NAMES:
        raise ValueError("Unknown operator credential.")
    return delete_operator_credential(name, database_path=database_path or get_database_path())
