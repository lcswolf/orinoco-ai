"""Encryption helpers for customer-owned hosting API credentials."""

from __future__ import annotations

import os

from cryptography.fernet import Fernet, InvalidToken


class HostingCredentialConfigurationError(RuntimeError):
    """The operator has not configured usable encryption for customer credentials."""


def _fernet() -> Fernet:
    """Load an operator-provided encryption key; never generate an ephemeral key."""
    key = os.environ.get("ORINOCO_HOSTING_ENCRYPTION_KEY", "").strip()
    if not key:
        raise HostingCredentialConfigurationError("Hosting credential encryption is not configured.")
    try:
        return Fernet(key.encode("ascii"))
    except (ValueError, UnicodeEncodeError) as exc:
        raise HostingCredentialConfigurationError("Hosting credential encryption is misconfigured.") from exc


def encrypt_client_token(token: str) -> str:
    if not token or len(token) > 512:
        raise ValueError("Invalid Pterodactyl Client API key.")
    return _fernet().encrypt(token.encode("utf-8")).decode("ascii")


def decrypt_client_token(encrypted_token: str) -> str:
    try:
        return _fernet().decrypt(encrypted_token.encode("ascii")).decode("utf-8")
    except (InvalidToken, UnicodeEncodeError, UnicodeDecodeError, ValueError) as exc:
        raise RuntimeError("The stored hosting credential cannot be decrypted.") from exc
