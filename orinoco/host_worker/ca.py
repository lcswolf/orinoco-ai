"""Local Orinoco Host Worker CA and short-lived client certificate issuer.

The CA key is separate from worker keys, stored only in a private persistent
directory, and never returned by this module. Callers must authorise and consume
the one-time enrolment token before invoking certificate issuance.
"""
from __future__ import annotations

import hashlib
import os
import stat
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cryptography import x509
from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from .csr import validate_worker_csr

_CA_KEY_NAME = "host-worker-ca-key.pem"
_CA_CERT_NAME = "host-worker-ca-cert.pem"
_MAX_KEY_BYTES = 16 * 1024
_MAX_CERT_BYTES = 64 * 1024
_MAX_CERT_DAYS = 90


class HostWorkerCAError(RuntimeError):
    """The Host Worker certificate authority is unavailable or unsafe."""


@dataclass(frozen=True)
class IssuedWorkerCertificate:
    """Public certificate material returned to the authorised enrolment flow."""

    worker_id: str
    serial_number: str
    fingerprint_sha256: str
    not_before: str
    not_after: str
    certificate_pem: bytes
    ca_certificate_pem: bytes


class HostWorkerCertificateAuthority:
    """Create or load one local Ed25519 CA and issue constrained client certs."""

    def __init__(self, ca_directory: Path):
        self.ca_directory = Path(ca_directory)
        if not self.ca_directory.is_absolute():
            raise ValueError("CA directory must be an absolute path.")
        self._ensure_private_directory()

    def _ensure_private_directory(self) -> None:
        for ancestor in reversed(self.ca_directory.parents):
            try:
                info = ancestor.lstat()
            except FileNotFoundError:
                continue
            except OSError as exc:
                raise HostWorkerCAError("CA path cannot be inspected safely.") from exc
            if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
                raise HostWorkerCAError("CA path ancestors must be real directories.")
        try:
            try:
                info = self.ca_directory.lstat()
            except FileNotFoundError:
                self.ca_directory.mkdir(parents=True, exist_ok=True, mode=0o700)
                info = self.ca_directory.lstat()
        except OSError as exc:
            raise HostWorkerCAError("CA directory could not be created safely.") from exc
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
            raise HostWorkerCAError("CA directory must be a real directory.")
        if info.st_uid != os.geteuid():
            raise HostWorkerCAError("CA directory must be owned by the Orinoco service account.")
        if info.st_mode & 0o077:
            raise HostWorkerCAError("CA directory must not be accessible by group or other users.")

    def _write_new_private_file(self, path: Path, content: bytes, mode: int) -> None:
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
        flags |= getattr(os, "O_NOFOLLOW", 0)
        try:
            descriptor = os.open(path, flags, mode)
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(content)
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(path, mode, follow_symlinks=False)
        except FileExistsError:
            raise HostWorkerCAError("CA key material already exists; refusing to overwrite it.") from None
        except OSError as exc:
            raise HostWorkerCAError("CA material could not be written safely.") from exc

    def _read_file(self, path: Path, *, max_bytes: int, private: bool) -> bytes:
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
        descriptor = -1
        try:
            descriptor = os.open(path, flags)
            info = os.fstat(descriptor)
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid():
                raise HostWorkerCAError("CA material must be a regular file owned by Orinoco.")
            if private and info.st_mode & 0o077:
                raise HostWorkerCAError("CA private key must be owner-only and owned by Orinoco.")
            if not private and info.st_mode & 0o022:
                raise HostWorkerCAError("CA certificate must not be group/world writable.")
            if info.st_size > max_bytes:
                raise HostWorkerCAError("CA material exceeds its size limit.")
            with os.fdopen(descriptor, "rb") as handle:
                descriptor = -1
                data = handle.read(max_bytes + 1)
            if len(data) > max_bytes:
                raise HostWorkerCAError("CA material exceeds its size limit.")
            return data
        except HostWorkerCAError:
            raise
        except OSError as exc:
            raise HostWorkerCAError("CA material could not be read safely.") from exc
        finally:
            if descriptor >= 0:
                os.close(descriptor)

    def _load_or_create(self) -> tuple[Ed25519PrivateKey, x509.Certificate]:
        key_path = self.ca_directory / _CA_KEY_NAME
        cert_path = self.ca_directory / _CA_CERT_NAME
        for path in (key_path, cert_path):
            try:
                info = path.lstat()
            except FileNotFoundError:
                continue
            except OSError as exc:
                raise HostWorkerCAError("CA material cannot be inspected safely.") from exc
            if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
                raise HostWorkerCAError("CA material must be regular files, not symlinks.")
        key_exists, cert_exists = key_path.exists(), cert_path.exists()
        if key_exists != cert_exists:
            raise HostWorkerCAError("CA key and certificate are incomplete; refusing automatic regeneration.")
        if not key_exists:
            key = Ed25519PrivateKey.generate()
            now = datetime.now(timezone.utc)
            subject = x509.Name([
                x509.NameAttribute(NameOID.COMMON_NAME, "Orinoco Host Worker Root CA v1")
            ])
            cert = (
                x509.CertificateBuilder()
                .subject_name(subject)
                .issuer_name(subject)
                .public_key(key.public_key())
                .serial_number(x509.random_serial_number())
                .not_valid_before(now - timedelta(minutes=5))
                .not_valid_after(now + timedelta(days=3650))
                .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
                .add_extension(
                    x509.KeyUsage(
                        digital_signature=False,
                        content_commitment=False,
                        key_encipherment=False,
                        data_encipherment=False,
                        key_agreement=False,
                        key_cert_sign=True,
                        crl_sign=True,
                        encipher_only=None,
                        decipher_only=None,
                    ),
                    critical=True,
                )
                .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
                .sign(key, algorithm=None)
            )
            key_pem = key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            )
            cert_pem = cert.public_bytes(serialization.Encoding.PEM)
            try:
                self._write_new_private_file(key_path, key_pem, 0o600)
                self._write_new_private_file(cert_path, cert_pem, 0o644)
            except HostWorkerCAError:
                try:
                    key_path.unlink(missing_ok=True)
                except OSError:
                    pass
                raise
            return key, cert

        try:
            key_data = self._read_file(key_path, max_bytes=_MAX_KEY_BYTES, private=True)
            cert_data = self._read_file(cert_path, max_bytes=_MAX_CERT_BYTES, private=False)
            key = serialization.load_pem_private_key(key_data, password=None)
            cert = x509.load_pem_x509_certificate(cert_data)
        except HostWorkerCAError:
            raise
        except (OSError, ValueError, TypeError, UnsupportedAlgorithm) as exc:
            raise HostWorkerCAError("CA material could not be loaded safely.") from exc
        if not isinstance(key, Ed25519PrivateKey):
            raise HostWorkerCAError("CA private key must use Ed25519.")
        private_public = key.public_key().public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
        )
        certificate_public = cert.public_key().public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
        )
        if private_public != certificate_public or cert.subject != cert.issuer:
            raise HostWorkerCAError("CA certificate does not match its private key.")
        try:
            constraints = cert.extensions.get_extension_for_class(x509.BasicConstraints).value
            usage = cert.extensions.get_extension_for_class(x509.KeyUsage).value
            key.public_key().verify(cert.signature, cert.tbs_certificate_bytes)
        except (x509.ExtensionNotFound, InvalidSignature, ValueError) as exc:
            raise HostWorkerCAError("CA certificate failed its self-signature or constraints check.") from exc
        if not constraints.ca or constraints.path_length != 0 or not usage.key_cert_sign or not usage.crl_sign:
            raise HostWorkerCAError("CA certificate constraints are invalid.")
        now = datetime.now(timezone.utc)
        if cert.not_valid_before_utc > now:
            raise HostWorkerCAError("CA certificate is not yet valid.")
        if cert.not_valid_after_utc <= now:
            raise HostWorkerCAError("CA certificate has expired.")
        return key, cert

    def is_initialized(self) -> bool:
        """Return CA setup state without generating or reading private key material."""
        states: list[bool] = []
        for path in (self.ca_directory / _CA_KEY_NAME, self.ca_directory / _CA_CERT_NAME):
            try:
                info = path.lstat()
            except FileNotFoundError:
                states.append(False)
                continue
            except OSError as exc:
                raise HostWorkerCAError("CA material cannot be inspected safely.") from exc
            if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
                raise HostWorkerCAError("CA material must be regular files, not symlinks.")
            states.append(True)
        if states[0] != states[1]:
            raise HostWorkerCAError("CA key and certificate are incomplete; refusing automatic regeneration.")
        return states[0]

    def initialize(self) -> bytes:
        """Explicitly create the local CA on an administrator-authorised action."""
        _, certificate = self._load_or_create()
        return certificate.public_bytes(serialization.Encoding.PEM)

    def _load_existing(self) -> tuple[Ed25519PrivateKey, x509.Certificate]:
        key_path = self.ca_directory / _CA_KEY_NAME
        cert_path = self.ca_directory / _CA_CERT_NAME
        if not key_path.exists() and not cert_path.exists():
            raise HostWorkerCAError("Host Worker CA has not been explicitly initialized.")
        return self._load_or_create()

    def ca_certificate_pem(self) -> bytes:
        """Return the public CA certificate only; never initialize it implicitly."""
        _, certificate = self._load_existing()
        return certificate.public_bytes(serialization.Encoding.PEM)

    def issue_client_certificate(
        self,
        csr_pem: bytes,
        *,
        expected_worker_id: str,
        now: datetime | None = None,
        lifetime_days: int = 30,
    ) -> IssuedWorkerCertificate:
        """Issue a short-lived client-auth certificate for a validated worker CSR.

        The caller is responsible for authorising and atomically consuming the
        matching one-time enrolment token before making this call.
        """
        if isinstance(lifetime_days, bool) or not isinstance(lifetime_days, int) or not 1 <= lifetime_days <= _MAX_CERT_DAYS:
            raise ValueError("Client certificate lifetime must be between 1 and 90 days.")
        issued_at = now or datetime.now(timezone.utc)
        if not isinstance(issued_at, datetime) or issued_at.tzinfo is None or issued_at.utcoffset() is None:
            raise ValueError("Certificate issue time must be timezone-aware.")
        issued_at = issued_at.astimezone(timezone.utc)
        validated = validate_worker_csr(csr_pem, expected_worker_id=expected_worker_id)
        request = x509.load_pem_x509_csr(csr_pem)
        ca_key, ca_cert = self._load_existing()
        serial = x509.random_serial_number()
        certificate = (
            x509.CertificateBuilder()
            .subject_name(request.subject)
            .issuer_name(ca_cert.subject)
            .public_key(request.public_key())
            .serial_number(serial)
            .not_valid_before(issued_at - timedelta(minutes=2))
            .not_valid_after(issued_at + timedelta(days=lifetime_days))
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(
                x509.KeyUsage(
                    digital_signature=True,
                    content_commitment=False,
                    key_encipherment=False,
                    data_encipherment=False,
                    key_agreement=False,
                    key_cert_sign=False,
                    crl_sign=False,
                    encipher_only=None,
                    decipher_only=None,
                ),
                critical=True,
            )
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CLIENT_AUTH]), critical=False)
            .add_extension(
                request.extensions.get_extension_for_class(x509.SubjectAlternativeName).value,
                critical=False,
            )
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(request.public_key()), critical=False)
            .sign(ca_key, algorithm=None)
        )
        der = certificate.public_bytes(serialization.Encoding.DER)
        return IssuedWorkerCertificate(
            worker_id=validated.worker_id,
            serial_number=str(serial),
            fingerprint_sha256=hashlib.sha256(der).hexdigest(),
            not_before=certificate.not_valid_before_utc.isoformat(),
            not_after=certificate.not_valid_after_utc.isoformat(),
            certificate_pem=certificate.public_bytes(serialization.Encoding.PEM),
            ca_certificate_pem=ca_cert.public_bytes(serialization.Encoding.PEM),
        )
