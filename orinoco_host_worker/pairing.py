"""HTTPS one-time enrolment client for the standalone Host Worker."""
from __future__ import annotations

import json
import os
import re
import ssl
import stat
import tempfile
import shutil
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from cryptography import x509
from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from .identity import prepare_worker_identity

_MAX_RESPONSE_BYTES = 64 * 1024
_WORKER_ID = re.compile(r"^[0-9a-f]{32}$")


class WorkerPairingError(RuntimeError):
    """Worker could not securely complete one-time enrolment."""


@dataclass(frozen=True)
class WorkerPairingResult:
    """Non-secret pairing result suitable for a concise console message."""

    host_id: str
    worker_id: str
    serial_number: str
    certificate_fingerprint_sha256: str
    ca_fingerprint_sha256: str
    not_after: str


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Never forward a one-time enrolment token to a redirect target."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _validate_orinoco_url(value: str) -> str:
    if not isinstance(value, str) or not value or len(value) > 2048:
        raise WorkerPairingError("Orinoco URL is invalid.")
    try:
        parsed = urllib.parse.urlsplit(value)
        port = parsed.port
    except ValueError as exc:
        raise WorkerPairingError("Orinoco URL is invalid.") from exc
    if (
        parsed.scheme.lower() != "https"
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
        or parsed.path not in {"", "/"}
    ):
        raise WorkerPairingError("Pairing requires an HTTPS Orinoco origin URL without credentials or a path.")
    host = parsed.hostname
    if not host.isascii():
        raise WorkerPairingError("Orinoco hostname must be an ASCII DNS name or IP address.")
    if ":" in host:
        host = f"[{host}]"
    netloc = host if port is None else f"{host}:{port}"
    return f"https://{netloc}"


def _load_and_validate_certificates(
    *,
    certificate_pem: bytes,
    ca_certificate_pem: bytes,
    worker_id: str,
    expected_public_key: Ed25519PublicKey,
    expected_serial: str,
    expected_fingerprint: str,
) -> tuple[x509.Certificate, str]:
    try:
        chain = x509.load_pem_x509_certificates(certificate_pem)
        if len(chain) != 2:
            raise WorkerPairingError("Orinoco must return exactly a worker leaf and intermediate certificate.")
        certificate, intermediate = chain
        root = x509.load_pem_x509_certificate(ca_certificate_pem)
    except (ValueError, TypeError) as exc:
        raise WorkerPairingError("Orinoco returned an invalid certificate chain.") from exc

    root_key = root.public_key()
    intermediate_key = intermediate.public_key()
    if not isinstance(root_key, Ed25519PublicKey) or not isinstance(intermediate_key, Ed25519PublicKey):
        raise WorkerPairingError("Orinoco CA chain must use Ed25519.")
    try:
        root_constraints = root.extensions.get_extension_for_class(x509.BasicConstraints).value
        root_usage = root.extensions.get_extension_for_class(x509.KeyUsage).value
        intermediate_constraints = intermediate.extensions.get_extension_for_class(x509.BasicConstraints).value
        intermediate_usage = intermediate.extensions.get_extension_for_class(x509.KeyUsage).value
        constraints = certificate.extensions.get_extension_for_class(x509.BasicConstraints).value
        usage = certificate.extensions.get_extension_for_class(x509.KeyUsage).value
        extended_usage = certificate.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
        san = certificate.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        root_key.verify(root.signature, root.tbs_certificate_bytes)
        root_key.verify(intermediate.signature, intermediate.tbs_certificate_bytes)
        intermediate_key.verify(certificate.signature, certificate.tbs_certificate_bytes)
    except (x509.ExtensionNotFound, InvalidSignature, ValueError, UnsupportedAlgorithm) as exc:
        raise WorkerPairingError("Worker certificate chain failed its signature or constraints checks.") from exc

    if (
        root.subject != root.issuer
        or intermediate.issuer != root.subject
        or certificate.issuer != intermediate.subject
        or not root_constraints.ca
        or root_constraints.path_length != 1
        or not root_usage.key_cert_sign
        or not root_usage.crl_sign
        or not intermediate_constraints.ca
        or intermediate_constraints.path_length != 0
        or not intermediate_usage.key_cert_sign
        or not intermediate_usage.crl_sign
        or not root.extensions.get_extension_for_class(x509.BasicConstraints).critical
        or not intermediate.extensions.get_extension_for_class(x509.BasicConstraints).critical
    ):
        raise WorkerPairingError("Orinoco root or intermediate CA constraints are invalid.")

    certificate_public_key = certificate.public_key()
    if not isinstance(certificate_public_key, Ed25519PublicKey):
        raise WorkerPairingError("Worker client certificate does not use Ed25519.")
    expected_der = expected_public_key.public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    actual_der = certificate_public_key.public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    common_names = certificate.subject.get_attributes_for_oid(NameOID.COMMON_NAME)
    uris = san.get_values_for_type(x509.UniformResourceIdentifier)
    subject_attributes = [attribute for rdn in certificate.subject.rdns for attribute in rdn]
    if (
        actual_der != expected_der
        or len(subject_attributes) != 1
        or len(common_names) != 1
        or common_names[0].value != worker_id
        or uris != [f"urn:orinoco:worker:{worker_id}"]
        or len(san) != 1
        or constraints.ca
        or not usage.digital_signature
        or usage.content_commitment
        or usage.key_encipherment
        or usage.data_encipherment
        or usage.key_agreement
        or usage.key_cert_sign
        or usage.crl_sign
        or list(extended_usage) != [ExtendedKeyUsageOID.CLIENT_AUTH]
        or not expected_serial.isascii()
        or not expected_serial.isdigit()
        or str(int(expected_serial)) != expected_serial
        or certificate.serial_number != int(expected_serial)
    ):
        raise WorkerPairingError("Worker client certificate identity or usage does not match this host.")

    now = datetime.now(timezone.utc)
    for ca_certificate in (root, intermediate):
        if ca_certificate.not_valid_before_utc > now or ca_certificate.not_valid_after_utc <= now:
            raise WorkerPairingError("Orinoco CA chain contains a certificate that is not currently valid.")
    if intermediate.not_valid_before_utc < root.not_valid_before_utc or intermediate.not_valid_after_utc > root.not_valid_after_utc:
        raise WorkerPairingError("Orinoco intermediate validity exceeds the offline root.")
    if certificate.not_valid_before_utc > now + timedelta(minutes=2):
        raise WorkerPairingError("Worker client certificate is not yet valid.")
    if certificate.not_valid_after_utc <= now:
        raise WorkerPairingError("Worker client certificate is already expired.")
    if certificate.not_valid_after_utc <= certificate.not_valid_before_utc:
        raise WorkerPairingError("Worker client certificate validity interval is invalid.")
    if certificate.not_valid_after_utc > now + timedelta(hours=24, minutes=5):
        raise WorkerPairingError("Worker client certificate validity exceeds the fixed 24-hour lifetime.")
    fingerprint = certificate.fingerprint(hashes.SHA256()).hex()
    if not re.fullmatch(r"[0-9a-f]{64}", expected_fingerprint) or fingerprint != expected_fingerprint:
        raise WorkerPairingError("Worker client certificate fingerprint does not match the enrolment response.")
    ca_fingerprint = root.fingerprint(hashes.SHA256()).hex()
    return certificate, ca_fingerprint



def _write_staging_file(directory: Path, name: str, content: bytes, mode: int) -> None:
    """Create one private staging file without following links or replacing data."""
    if (
        not isinstance(name, str)
        or not name
        or Path(name).name != name
        or name in {".", ".."}
        or not isinstance(content, bytes)
        or mode not in {0o600, 0o644}
    ):
        raise WorkerPairingError("Worker pairing staging file parameters are invalid.")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(directory / name, flags, mode)
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
    except OSError as exc:
        raise WorkerPairingError("Worker pairing staging file could not be written safely.") from exc


def _persist_pairing_bundle(directory: Path, metadata: dict[str, object], certificate_pem: bytes, ca_certificate_pem: bytes) -> None:
    target = directory / "pairing"
    if target.exists() or target.is_symlink():
        raise WorkerPairingError("Worker already has a pairing bundle; certificate rotation must be a separate authorised operation.")
    try:
        staging = Path(tempfile.mkdtemp(prefix=".pairing-", dir=directory))
    except OSError as exc:
        raise WorkerPairingError("Worker pairing staging directory could not be created safely.") from exc
    try:
        _write_staging_file(staging, "worker-client-cert.pem", certificate_pem, 0o600)
        _write_staging_file(staging, "worker-ca-cert.pem", ca_certificate_pem, 0o644)
        _write_staging_file(
            staging,
            "worker-pairing.json",
            json.dumps(metadata, separators=(",", ":"), sort_keys=True).encode("utf-8"),
            0o600,
        )
        os.chmod(staging, 0o700)
        staging_fd = os.open(staging, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(staging_fd)
        finally:
            os.close(staging_fd)
        if target.exists() or target.is_symlink():
            raise WorkerPairingError("Worker pairing state changed during certificate installation.")
        os.rename(staging, target)
        directory_fd = os.open(directory, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    except WorkerPairingError:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    except OSError as exc:
        shutil.rmtree(staging, ignore_errors=True)
        raise WorkerPairingError("Worker pairing bundle could not be stored safely.") from exc


def pair_worker(
    *,
    orinoco_url: str,
    token: str,
    state_dir: Path,
    expected_ca_fingerprint_sha256: str,
    heartbeat_url: str | None = None,
    opener: Any | None = None,
) -> WorkerPairingResult:
    """Submit a public CSR over verified HTTPS and persist the returned cert chain."""
    base_url = _validate_orinoco_url(orinoco_url)
    heartbeat_base_url = None
    if heartbeat_url is not None:
        heartbeat_base_url = _validate_orinoco_url(heartbeat_url)
        if urllib.parse.urlsplit(heartbeat_base_url).hostname == urllib.parse.urlsplit(base_url).hostname:
            raise WorkerPairingError("Heartbeat endpoint must use a separate worker-only hostname.")
    if not isinstance(token, str) or not token or len(token) > 128 or not token.isascii():
        raise WorkerPairingError("One-time enrolment token is invalid.")
    if not isinstance(expected_ca_fingerprint_sha256, str) or not re.fullmatch(
        r"[0-9a-f]{64}", expected_ca_fingerprint_sha256
    ):
        raise WorkerPairingError("Expected Orinoco CA fingerprint must be a SHA-256 hex digest.")

    directory = Path(state_dir)
    pairing_directory = directory / "pairing"
    if pairing_directory.exists() or pairing_directory.is_symlink():
        raise WorkerPairingError("Worker already has a pairing bundle; certificate rotation must be a separate authorised operation.")
    identity = prepare_worker_identity(directory)
    private_key_path = directory / "worker-identity-ed25519.pem"
    descriptor = -1
    try:
        descriptor = os.open(
            private_key_path,
            os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0),
        )
        key_info = os.fstat(descriptor)
        if (
            not stat.S_ISREG(key_info.st_mode)
            or key_info.st_nlink != 1
            or key_info.st_mode & 0o077
            or (hasattr(os, "geteuid") and key_info.st_uid != os.geteuid())
            or key_info.st_size <= 0
            or key_info.st_size > 4096
        ):
            raise WorkerPairingError("Worker identity key permissions are unsafe.")
        with os.fdopen(descriptor, "rb") as stream:
            descriptor = -1
            private_key_data = stream.read(4097)
        if len(private_key_data) > 4096:
            raise WorkerPairingError("Worker identity key exceeds its size limit.")
        private_key = serialization.load_pem_private_key(private_key_data, password=None)
    except WorkerPairingError:
        raise
    except (OSError, ValueError, TypeError, UnsupportedAlgorithm) as exc:
        raise WorkerPairingError("Worker identity key could not be loaded safely.") from exc
    finally:
        if descriptor >= 0:
            os.close(descriptor)
    if not isinstance(private_key, Ed25519PrivateKey):
        raise WorkerPairingError("Worker identity key must use Ed25519.")

    payload = json.dumps(
        {"token": token, "csr_pem": identity.csr_pem.decode("ascii")},
        separators=(",", ":"),
    ).encode("utf-8")
    request = urllib.request.Request(
        f"{base_url}/api/host-worker/v1/enrol",
        data=payload,
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    if opener is None:
        context = ssl.create_default_context()
        opener = urllib.request.build_opener(
            _NoRedirect(),
            urllib.request.HTTPSHandler(context=context),
        )
    try:
        with opener.open(request, timeout=15) as response:
            if response.getcode() != 200:
                raise WorkerPairingError("Orinoco enrolment request was rejected.")
            response_data = response.read(_MAX_RESPONSE_BYTES + 1)
    except urllib.error.HTTPError as exc:
        raise WorkerPairingError(f"Orinoco enrolment request failed with HTTP {exc.code}.") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise WorkerPairingError("Could not establish a verified HTTPS connection to Orinoco.") from exc
    if len(response_data) > _MAX_RESPONSE_BYTES:
        raise WorkerPairingError("Orinoco enrolment response exceeded its size limit.")
    try:
        result = json.loads(response_data)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise WorkerPairingError("Orinoco returned an invalid enrolment response.") from exc
    if not isinstance(result, dict):
        raise WorkerPairingError("Orinoco returned an invalid enrolment response.")

    required = ("host_id", "installation_id", "worker_id", "serial_number", "fingerprint_sha256", "certificate_pem", "ca_certificate_pem")
    if any(not isinstance(result.get(field), str) or not result[field] for field in required):
        raise WorkerPairingError("Orinoco enrolment response is missing required certificate fields.")
    if result["worker_id"] != identity.worker_id or not _WORKER_ID.fullmatch(result["worker_id"]):
        raise WorkerPairingError("Orinoco enrolment response is bound to a different worker identity.")
    if not result["host_id"].isascii() or len(result["host_id"]) > 128:
        raise WorkerPairingError("Orinoco returned an invalid host identity.")
    if not result["installation_id"].isascii() or not result["installation_id"] or len(result["installation_id"]) > 128:
        raise WorkerPairingError("Orinoco returned an invalid installation identity.")
    if result.get("protocol_version") != 1:
        raise WorkerPairingError("Orinoco returned an unsupported worker protocol version.")
    try:
        certificate_pem = result["certificate_pem"].encode("ascii")
        ca_certificate_pem = result["ca_certificate_pem"].encode("ascii")
        certificate, ca_fingerprint = _load_and_validate_certificates(
            certificate_pem=certificate_pem,
            ca_certificate_pem=ca_certificate_pem,
            worker_id=identity.worker_id,
            expected_public_key=private_key.public_key(),
            expected_serial=result["serial_number"],
            expected_fingerprint=result["fingerprint_sha256"],
        )
    except (UnicodeEncodeError, ValueError) as exc:
        raise WorkerPairingError("Orinoco returned invalid certificate material.") from exc

    if ca_fingerprint != expected_ca_fingerprint_sha256:
        raise WorkerPairingError("Orinoco CA fingerprint does not match the administrator-provided value.")

    metadata = {
        "schema_version": 1,
        "host_id": result["host_id"],
        "installation_id": result["installation_id"],
        "worker_id": identity.worker_id,
        "protocol_version": 1,
        "serial_number": str(certificate.serial_number),
        "certificate_fingerprint_sha256": result["fingerprint_sha256"],
        "ca_fingerprint_sha256": ca_fingerprint,
        "not_after": certificate.not_valid_after_utc.isoformat(),
        "client_certificate_pem": certificate_pem.decode("ascii"),
        "renewal_attempt_at": None,
        "orinoco_url": base_url,
        "heartbeat_url": heartbeat_base_url,
    }
    _persist_pairing_bundle(directory, metadata, certificate_pem, ca_certificate_pem)
    return WorkerPairingResult(
        host_id=result["host_id"],
        worker_id=identity.worker_id,
        serial_number=str(certificate.serial_number),
        certificate_fingerprint_sha256=result["fingerprint_sha256"],
        ca_fingerprint_sha256=ca_fingerprint,
        not_after=certificate.not_valid_after_utc.isoformat(),
    )