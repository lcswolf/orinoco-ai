"""Worker-owned identity key and CSR preparation for secure enrolment.

The private key is generated and retained on the worker host. Only the CSR/public
identity may be sent to Orinoco; this module never exports private key material.
"""
from __future__ import annotations

import hashlib
import os
import stat
from dataclasses import dataclass
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.x509.oid import NameOID

_PRIVATE_KEY_NAME = "worker-identity-ed25519.pem"
_MAX_KEY_BYTES = 4096


class WorkerIdentityError(RuntimeError):
    """Worker identity could not be safely created or loaded."""


@dataclass(frozen=True)
class WorkerIdentity:
    """Public worker identity and CSR; private key bytes are never returned."""

    worker_id: str
    csr_pem: bytes


def _validate_state_dir(state_dir: Path) -> Path:
    state_dir = Path(state_dir)
    if not state_dir.is_absolute():
        raise WorkerIdentityError("Worker state directory must be absolute.")
    for parent in reversed(state_dir.parents):
        try:
            info = parent.lstat()
        except FileNotFoundError:
            continue
        except OSError as exc:
            raise WorkerIdentityError("Worker state path cannot be inspected safely.") from exc
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
            raise WorkerIdentityError("Worker state path must not contain symlinks.")
    try:
        state_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        info = state_dir.lstat()
    except OSError as exc:
        raise WorkerIdentityError("Worker state directory is unavailable.") from exc
    if not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode):
        raise WorkerIdentityError("Worker state directory must be a real directory and must not contain symlinks.")
    if info.st_mode & 0o077:
        raise WorkerIdentityError("Worker state directory must not be accessible by group or other users.")
    if hasattr(os, "geteuid") and info.st_uid != os.geteuid():
        raise WorkerIdentityError("Worker state directory must be owned by the worker account.")
    return state_dir


def _load_or_create_private_key(path: Path) -> Ed25519PrivateKey:
    if path.is_symlink():
        raise WorkerIdentityError("Worker private key must not be a symlink.")
    try:
        info = path.lstat()
    except FileNotFoundError:
        info = None
    except OSError as exc:
        raise WorkerIdentityError("Worker private key cannot be inspected.") from exc

    if info is not None:
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_mode & 0o077:
            raise WorkerIdentityError("Worker private key must be a private regular file with one link.")
        if hasattr(os, "geteuid") and info.st_uid != os.geteuid():
            raise WorkerIdentityError("Worker private key must be owned by the worker account.")
        if info.st_size <= 0 or info.st_size > _MAX_KEY_BYTES:
            raise WorkerIdentityError("Worker private key has an invalid size.")
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
        try:
            fd = os.open(path, flags)
            opened_info = os.fstat(fd)
            if (
                not stat.S_ISREG(opened_info.st_mode)
                or opened_info.st_dev != info.st_dev
                or opened_info.st_ino != info.st_ino
                or opened_info.st_nlink != 1
                or opened_info.st_mode & 0o077
                or (hasattr(os, "geteuid") and opened_info.st_uid != os.geteuid())
                or opened_info.st_size <= 0
                or opened_info.st_size > _MAX_KEY_BYTES
            ):
                os.close(fd)
                raise WorkerIdentityError("Worker private key changed or failed its safety checks.")
            with os.fdopen(fd, "rb") as stream:
                data = stream.read(_MAX_KEY_BYTES + 1)
        except WorkerIdentityError:
            raise
        except OSError as exc:
            raise WorkerIdentityError("Worker private key could not be read safely.") from exc
        if len(data) > _MAX_KEY_BYTES:
            raise WorkerIdentityError("Worker private key has an invalid size.")
        try:
            key = serialization.load_pem_private_key(data, password=None)
        except (TypeError, ValueError) as exc:
            raise WorkerIdentityError("Worker private key is invalid.") from exc
        if not isinstance(key, Ed25519PrivateKey):
            raise WorkerIdentityError("Worker private key must use Ed25519.")
        return key

    key = Ed25519PrivateKey.generate()
    data = key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(path, flags, 0o600)
    except FileExistsError:
        return _load_or_create_private_key(path)
    except OSError as exc:
        raise WorkerIdentityError("Worker private key could not be created safely.") from exc
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
    except OSError as exc:
        try:
            path.unlink()
        except OSError:
            pass
        raise WorkerIdentityError("Worker private key could not be written safely.") from exc
    return key


def prepare_worker_identity(state_dir: Path) -> WorkerIdentity:
    """Create or reuse the host-local key and return a signed public CSR.

    The returned CSR is safe to transmit during enrolment. The corresponding
    private key remains in the state directory and is never returned.
    """
    directory = _validate_state_dir(Path(state_dir))
    key = _load_or_create_private_key(directory / _PRIVATE_KEY_NAME)
    public_key = key.public_key()
    public_der = public_key.public_bytes(
        encoding=serialization.Encoding.DER,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    worker_id = hashlib.sha256(public_der).hexdigest()[:32]
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, worker_id)])
    csr = (
        x509.CertificateSigningRequestBuilder()
        .subject_name(subject)
        .add_extension(
            x509.SubjectAlternativeName([x509.UniformResourceIdentifier(f"urn:orinoco:worker:{worker_id}")]),
            critical=False,
        )
        .sign(key, algorithm=None)
    )
    if not csr.is_signature_valid:
        raise WorkerIdentityError("Generated worker identity request did not verify.")
    return WorkerIdentity(worker_id=worker_id, csr_pem=csr.public_bytes(serialization.Encoding.PEM))
