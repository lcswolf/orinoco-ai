"""Encryption helpers for operator and customer credentials.

The master key is stored in a private file beside the persistent SQLite database.
A legacy environment variable remains supported and is migrated by the Admin UI.
"""
from __future__ import annotations

import hmac
import os
import stat
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

from orinoco.db import get_database_path


class HostingCredentialConfigurationError(RuntimeError):
    """The operator has not configured usable encryption for customer credentials."""


def _key_path(database_path: Path | None = None) -> Path:
    return (database_path or get_database_path()).parent / ".orinoco-credential-encryption.key"


def _validate_key(value: bytes) -> bytes:
    try:
        Fernet(value.strip())
    except (ValueError, TypeError) as exc:
        raise HostingCredentialConfigurationError(
            "The stored credential encryption key is invalid. Restore the original key before continuing."
        ) from exc
    return value.strip()


def _read_key_file(path: Path) -> bytes:
    if path.is_symlink():
        raise HostingCredentialConfigurationError("The credential encryption key file must not be a symbolic link.")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
    try:
        descriptor = os.open(path, flags)
    except OSError as exc:
        raise HostingCredentialConfigurationError("The credential encryption key file cannot be opened securely.") from exc
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode):
            raise HostingCredentialConfigurationError("The credential encryption key path must be a regular file.")
        if stat.S_IMODE(info.st_mode) & 0o077:
            try:
                os.fchmod(descriptor, 0o600)
            except OSError as exc:
                raise HostingCredentialConfigurationError("Unable to secure credential encryption key permissions.") from exc
        with os.fdopen(descriptor, "rb", closefd=False) as stream:
            value = stream.read(256)
        if len(value) > 128:
            raise HostingCredentialConfigurationError("The stored credential encryption key has an invalid size.")
        return _validate_key(value)
    finally:
        os.close(descriptor)


def _write_key_file(path: Path, value: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        path.parent.chmod(0o700)
    except OSError as exc:
        raise HostingCredentialConfigurationError("Unable to secure the credential storage directory.") from exc
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
    try:
        descriptor = os.open(path, flags, 0o600)
    except FileExistsError:
        return
    except OSError as exc:
        raise HostingCredentialConfigurationError("Unable to create the credential encryption key securely.") from exc
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(value)
            stream.flush()
            os.fsync(stream.fileno())
    except OSError as exc:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
        raise HostingCredentialConfigurationError("Unable to persist the credential encryption key.") from exc


def master_encryption_key_status(*, database_path: Path | None = None) -> dict[str, object]:
    """Describe key selection without exposing key material or changing stored credentials.

    A present key file always takes precedence over the legacy environment variable.
    If that file is invalid, report the problem rather than silently falling back to
    a potentially different key that could make existing ciphertext unrecoverable.
    """
    path = _key_path(database_path)
    file_status = "missing"
    file_key: bytes | None = None
    if path.exists() or path.is_symlink():
        try:
            file_key = _read_key_file(path)
            file_status = "valid"
        except (HostingCredentialConfigurationError, OSError):
            file_status = "invalid"

    environment_value = os.environ.get("ORINOCO_HOSTING_ENCRYPTION_KEY", "").strip()
    environment_status = "missing"
    environment_key: bytes | None = None
    if environment_value:
        try:
            environment_key = _validate_key(environment_value.encode("ascii"))
            environment_status = "valid"
        except (HostingCredentialConfigurationError, UnicodeEncodeError):
            environment_status = "invalid"

    file_is_selected = file_status != "missing"
    selected_source = (
        "file" if file_is_selected
        else "environment" if environment_key is not None
        else "none"
    )
    active_key_is_usable = (
        file_key is not None if file_is_selected
        else environment_key is not None
    )
    keys_match = (
        hmac.compare_digest(file_key, environment_key)
        if file_key is not None and environment_key is not None
        else None
    )
    return {
        "usable": bool(active_key_is_usable),
        "persistent": file_key is not None,
        "key_file_status": file_status,
        "environment_key_status": environment_status,
        "selected_key_source": selected_source,
        "file_and_environment_match": keys_match,
    }


def master_encryption_key_configured(*, database_path: Path | None = None) -> bool:
    """Return whether a valid persistent or legacy key is available."""
    path = _key_path(database_path)
    if path.exists() or path.is_symlink():
        _read_key_file(path)
        return True
    legacy = os.environ.get("ORINOCO_HOSTING_ENCRYPTION_KEY", "").strip()
    if not legacy:
        return False
    try:
        _validate_key(legacy.encode("ascii"))
    except UnicodeEncodeError as exc:
        raise HostingCredentialConfigurationError("Credential encryption is misconfigured.") from exc
    return True


def master_encryption_key_persistent(*, database_path: Path | None = None) -> bool:
    """Return whether the managed key file exists and can be read securely."""
    path = _key_path(database_path)
    if not path.exists() and not path.is_symlink():
        return False
    _read_key_file(path)
    return True


def ensure_master_encryption_key(*, database_path: Path | None = None) -> bool:
    """Create the master key once, or migrate the existing environment key unchanged.

    Returns True only when a new persistent key file was created. Existing keys are
    never rotated by this operation.
    """
    path = _key_path(database_path)
    if path.exists() or path.is_symlink():
        _read_key_file(path)
        return False
    legacy = os.environ.get("ORINOCO_HOSTING_ENCRYPTION_KEY", "").strip()
    try:
        key = _validate_key(legacy.encode("ascii")) if legacy else Fernet.generate_key()
    except UnicodeEncodeError as exc:
        raise HostingCredentialConfigurationError("Credential encryption is misconfigured.") from exc
    _write_key_file(path, key)
    _read_key_file(path)
    return True


def _fernet() -> Fernet:
    """Load the stable persistent key; retain legacy environment fallback."""
    path = _key_path()
    if path.exists() or path.is_symlink():
        return Fernet(_read_key_file(path))
    key = os.environ.get("ORINOCO_HOSTING_ENCRYPTION_KEY", "").strip()
    if not key:
        raise HostingCredentialConfigurationError("Credential encryption is not configured. Set it up in Admin.")
    try:
        return Fernet(key.encode("ascii"))
    except (ValueError, UnicodeEncodeError) as exc:
        raise HostingCredentialConfigurationError("Credential encryption is misconfigured.") from exc


def encrypt_client_token(token: str) -> str:
    if not token or len(token) > 512:
        raise ValueError("Invalid integration credential.")
    return _fernet().encrypt(token.encode("utf-8")).decode("ascii")


def decrypt_client_token(encrypted_token: str) -> str:
    try:
        return _fernet().decrypt(encrypted_token.encode("ascii")).decode("utf-8")
    except (InvalidToken, UnicodeEncodeError, UnicodeDecodeError, ValueError) as exc:
        raise RuntimeError("The stored hosting credential cannot be decrypted.") from exc
