"""Encrypted, staged backup and restore for the isolated signer state.

The offline root private key is intentionally not part of this format.
"""
from __future__ import annotations

import argparse
import base64
import getpass
import hashlib
import json
import os
import stat
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

_MAGIC = b"ORINOCO-HW-SIGNER-BACKUP-V1\x00"
_FILES = {
    "intermediate-key.pem": 0o600,
    "intermediate-cert.pem": 0o644,
    "root-cert.pem": 0o644,
    "revocations.json": 0o600,
    "worker-intermediate.crl.pem": 0o600,
}


class BackupError(RuntimeError):
    pass


def _derive_key(passphrase: str, salt: bytes) -> bytes:
    if not isinstance(passphrase, str) or len(passphrase) < 20:
        raise BackupError("backup passphrase must contain at least 20 characters")
    return Scrypt(salt=salt, length=32, n=2**15, r=8, p=1).derive(passphrase.encode("utf-8"))


def _read_state_file(directory: Path, name: str) -> bytes:
    path = directory / name
    try:
        descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        try:
            info = os.fstat(descriptor)
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid():
                raise BackupError("signer backup source must be regular files owned by the signer")
            if info.st_mode & 0o077 and name in {"intermediate-key.pem", "revocations.json", "worker-intermediate.crl.pem"}:
                raise BackupError("signer private state must be owner-only")
            if info.st_size > 256 * 1024:
                raise BackupError("signer backup source exceeds size limit")
            with os.fdopen(descriptor, "rb") as handle:
                descriptor = -1
                data = handle.read(256 * 1024 + 1)
        finally:
            if descriptor >= 0:
                os.close(descriptor)
    except OSError as exc:
        raise BackupError("signer backup source is incomplete or unsafe") from exc
    if len(data) > 256 * 1024:
        raise BackupError("signer backup source exceeds size limit")
    return data


def _validate_payload(files: dict[str, bytes]) -> None:
    try:
        key = serialization.load_pem_private_key(files["intermediate-key.pem"], password=None)
        intermediate = x509.load_pem_x509_certificate(files["intermediate-cert.pem"])
        root = x509.load_pem_x509_certificate(files["root-cert.pem"])
        crl = x509.load_pem_x509_crl(files["worker-intermediate.crl.pem"])
        ledger = json.loads(files["revocations.json"].decode("ascii"))
        number = ledger["crl_number"]
        serials = ledger["serials"]
    except (KeyError, ValueError, TypeError, UnicodeError, x509.ExtensionNotFound) as exc:
        raise BackupError("signer backup contents are invalid") from exc
    if not isinstance(key, Ed25519PrivateKey) or not isinstance(intermediate.public_key(), Ed25519PublicKey) or not isinstance(root.public_key(), Ed25519PublicKey):
        raise BackupError("signer backup must contain Ed25519 CA material")
    public_key = key.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    certificate_key = intermediate.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    if public_key != certificate_key or intermediate.issuer != root.subject or root.subject != root.issuer:
        raise BackupError("signer backup key or CA chain does not match")
    try:
        root.public_key().verify(root.signature, root.tbs_certificate_bytes)
        root.public_key().verify(intermediate.signature, intermediate.tbs_certificate_bytes)
        intermediate.public_key().verify(crl.signature, crl.tbs_certlist_bytes)
    except InvalidSignature as exc:
        raise BackupError("signer backup certificate or CRL signature is invalid") from exc
    now = datetime.now(timezone.utc)
    for cert in (root, intermediate):
        if cert.not_valid_before_utc > now or cert.not_valid_after_utc <= now:
            raise BackupError("signer backup CA certificate is expired or not yet valid")
        constraints = cert.extensions.get_extension_for_class(x509.BasicConstraints).value
        usage = cert.extensions.get_extension_for_class(x509.KeyUsage).value
        if not constraints.ca or not usage.key_cert_sign or not usage.crl_sign or not cert.extensions.get_extension_for_class(x509.BasicConstraints).critical:
            raise BackupError("signer backup CA constraints are invalid")
    if root.extensions.get_extension_for_class(x509.BasicConstraints).value.path_length != 1:
        raise BackupError("signer backup root path length is invalid")
    if intermediate.extensions.get_extension_for_class(x509.BasicConstraints).value.path_length != 0:
        raise BackupError("signer backup intermediate path length is invalid")
    if intermediate.not_valid_before_utc < root.not_valid_before_utc or intermediate.not_valid_after_utc > root.not_valid_after_utc:
        raise BackupError("signer backup intermediate validity exceeds the offline root")
    crl_number = crl.extensions.get_extension_for_class(x509.CRLNumber).value.crl_number
    if crl.issuer != intermediate.subject or crl_number != number or not isinstance(serials, list):
        raise BackupError("signer backup CRL and revocation ledger do not match")
    if crl.next_update_utc <= now or crl.last_update_utc > now:
        raise BackupError("signer backup CRL is expired or not yet valid")
    if any(isinstance(item, bool) or not isinstance(item, int) or item < 1 or item.bit_length() > 159 for item in serials):
        raise BackupError("signer backup revocation ledger contains invalid serials")
    ledger_serials = sorted(serials)
    crl_serials = sorted(item.serial_number for item in crl)
    if ledger_serials != crl_serials:
        raise BackupError("signer backup CRL contents do not match revocation ledger")


def create_backup(state_dir: Path, output: Path, passphrase: str) -> None:
    state_dir, output = Path(state_dir), Path(output)
    if not state_dir.is_absolute() or not output.is_absolute():
        raise BackupError("backup paths must be absolute")
    info = state_dir.lstat()
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
        raise BackupError("signer state directory must be private and signer-owned")
    files = {name: _read_state_file(state_dir, name) for name in _FILES}
    _validate_payload(files)
    encoded = {name: base64.b64encode(data).decode("ascii") for name, data in files.items()}
    manifest = {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}
    plaintext = json.dumps({"version": 1, "files": encoded, "sha256": manifest},
        sort_keys=True, separators=(",", ":")).encode("ascii")
    salt, nonce = os.urandom(16), os.urandom(12)
    ciphertext = AESGCM(_derive_key(passphrase, salt)).encrypt(nonce, plaintext, _MAGIC)
    blob = _MAGIC + salt + nonce + ciphertext
    output.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    descriptor = os.open(output, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
    with os.fdopen(descriptor, "wb") as handle:
        handle.write(blob)
        handle.flush()
        os.fsync(handle.fileno())


def restore_backup(backup_path: Path, staging_dir: Path, passphrase: str) -> None:
    backup_path, staging_dir = Path(backup_path), Path(staging_dir)
    if not backup_path.is_absolute() or not staging_dir.is_absolute():
        raise BackupError("restore paths must be absolute")
    if staging_dir.exists() or staging_dir.is_symlink():
        raise BackupError("restore staging directory already exists")
    descriptor = os.open(backup_path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077 or info.st_size > 2 * 1024 * 1024:
            raise BackupError("encrypted backup file is unsafe or too large")
        with os.fdopen(descriptor, "rb") as handle:
            descriptor = -1
            blob = handle.read(2 * 1024 * 1024 + 1)
    finally:
        if descriptor >= 0:
            os.close(descriptor)
    if not blob.startswith(_MAGIC) or len(blob) <= len(_MAGIC) + 28:
        raise BackupError("encrypted signer backup format is invalid")
    salt = blob[len(_MAGIC):len(_MAGIC) + 16]
    nonce = blob[len(_MAGIC) + 16:len(_MAGIC) + 28]
    try:
        plaintext = AESGCM(_derive_key(passphrase, salt)).decrypt(nonce, blob[len(_MAGIC) + 28:], _MAGIC)
        payload = json.loads(plaintext.decode("ascii"))
        if payload.get("version") != 1 or set(payload.get("files", {})) != set(_FILES) or set(payload.get("sha256", {})) != set(_FILES):
            raise BackupError("encrypted signer backup manifest is invalid")
        files = {name: base64.b64decode(payload["files"][name], validate=True) for name in _FILES}
        if any(hashlib.sha256(files[name]).hexdigest() != payload["sha256"][name] for name in _FILES):
            raise BackupError("encrypted signer backup integrity check failed")
    except BackupError:
        raise
    except Exception as exc:
        raise BackupError("backup authentication or decryption failed") from exc
    _validate_payload(files)
    staging_dir.mkdir(mode=0o700, parents=False, exist_ok=False)
    try:
        for name, data in files.items():
            descriptor = os.open(staging_dir / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), _FILES[name])
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
    except OSError as exc:
        raise BackupError("restore staging failed; do not activate the partial directory") from exc


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    backup = sub.add_parser("create")
    backup.add_argument("--state-dir", type=Path, default=Path("/var/lib/orinoco-host-worker-signer"))
    backup.add_argument("--output", type=Path, required=True)
    restore = sub.add_parser("restore")
    restore.add_argument("--backup", type=Path, required=True)
    restore.add_argument("--staging-dir", type=Path, required=True)
    args = parser.parse_args()
    first = getpass.getpass("Signer backup encryption passphrase (20+ characters): ")
    second = getpass.getpass("Confirm passphrase: ") if args.action == "create" else first
    if first != second:
        parser.error("passphrases do not match")
    if args.action == "create":
        create_backup(args.state_dir, args.output, first)
        print(f"Encrypted signer backup created: {args.output}")
    else:
        restore_backup(args.backup, args.staging_dir, first)
        print(f"Backup verified and restored to staging: {args.staging_dir}")
        print("Review permissions and manifest, then activate separately under an approved maintenance procedure.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
