"""Bounded mTLS heartbeat sender for the standalone Host Worker.

Only the fixed health fields accepted by Orinoco are transmitted. Local host
inventory remains in the owner-only heartbeat snapshot and is not uploaded.
"""
from __future__ import annotations

import fcntl
import json
import os
import re
import shutil
import ssl
import stat
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from cryptography import x509
from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

_MAX_METADATA_BYTES = 4096
_MAX_RESPONSE_BYTES = 4096
_MAX_SEQUENCE = (1 << 63) - 1
_WORKER_ID = re.compile(r"^[0-9a-f]{32}$")


class WorkerHeartbeatError(RuntimeError):
    """Worker could not safely deliver an authenticated heartbeat."""


@dataclass(frozen=True)
class WorkerHeartbeatResult:
    """Non-sensitive acknowledgement of one accepted heartbeat."""

    host_id: str
    worker_id: str
    sequence: int
    received_at: str


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Never forward a client certificate to a redirect target."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _read_owned_file(path: Path, *, max_bytes: int, private: bool) -> bytes:
    descriptor = -1
    try:
        descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        info = os.fstat(descriptor)
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_nlink != 1
            or (hasattr(os, "geteuid") and info.st_uid != os.geteuid())
            or (private and info.st_mode & 0o077)
            or (not private and info.st_mode & 0o022)
            or info.st_size <= 0
            or info.st_size > max_bytes
        ):
            raise WorkerHeartbeatError("Worker pairing file permissions or size are unsafe.")
        with os.fdopen(descriptor, "rb") as stream:
            descriptor = -1
            data = stream.read(max_bytes + 1)
        if len(data) > max_bytes:
            raise WorkerHeartbeatError("Worker pairing file exceeds its size limit.")
        return data
    except WorkerHeartbeatError:
        raise
    except OSError as exc:
        raise WorkerHeartbeatError("Worker pairing files could not be read safely.") from exc
    finally:
        if descriptor >= 0:
            os.close(descriptor)


def _validate_endpoint_url(value: object, *, pairing_url: str) -> str:
    if not isinstance(value, str) or not value or len(value) > 2048:
        raise WorkerHeartbeatError("Dedicated worker endpoint URL is missing or invalid.")
    try:
        parsed = urllib.parse.urlsplit(value)
        port = parsed.port
    except ValueError as exc:
        raise WorkerHeartbeatError("Dedicated worker endpoint URL is invalid.") from exc
    if (
        parsed.scheme.lower() != "https"
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
        or parsed.path not in {"", "/"}
        or not parsed.hostname.isascii()
    ):
        raise WorkerHeartbeatError("Heartbeat requires a dedicated HTTPS origin URL.")
    pairing_host = urllib.parse.urlsplit(pairing_url).hostname
    if parsed.hostname.lower() == (pairing_host or "").lower():
        raise WorkerHeartbeatError("Heartbeat URL must use the separate worker-only hostname.")
    host = parsed.hostname
    if ":" in host:
        host = f"[{host}]"
    netloc = host if port is None else f"{host}:{port}"
    return f"https://{netloc}"


def _load_pairing(state_dir: Path) -> tuple[dict[str, Any], Path, Path, Path]:
    directory = Path(state_dir)
    pairing_dir = directory / "pairing"
    try:
        info = pairing_dir.lstat()
    except OSError as exc:
        raise WorkerHeartbeatError("Worker pairing state is unavailable.") from exc
    if (
        stat.S_ISLNK(info.st_mode)
        or not stat.S_ISDIR(info.st_mode)
        or (hasattr(os, "geteuid") and info.st_uid != os.geteuid())
        or info.st_mode & 0o077
    ):
        raise WorkerHeartbeatError("Worker pairing directory permissions are unsafe.")

    metadata_bytes = _read_owned_file(pairing_dir / "worker-pairing.json", max_bytes=_MAX_METADATA_BYTES, private=True)
    try:
        metadata = json.loads(metadata_bytes)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise WorkerHeartbeatError("Worker pairing metadata is invalid.") from exc
    if not isinstance(metadata, dict) or metadata.get("schema_version") != 1:
        raise WorkerHeartbeatError("Worker pairing metadata version is unsupported.")
    required = ("host_id", "installation_id", "worker_id", "orinoco_url", "serial_number",
                "certificate_fingerprint_sha256", "ca_fingerprint_sha256", "not_after")
    if any(not isinstance(metadata.get(key), str) or not metadata[key] for key in required):
        raise WorkerHeartbeatError("Worker pairing metadata is incomplete.")
    if not _WORKER_ID.fullmatch(metadata["worker_id"]):
        raise WorkerHeartbeatError("Worker pairing identity is invalid.")
    if metadata.get("heartbeat_url") is None:
        raise WorkerHeartbeatError("No dedicated heartbeat endpoint was configured during pairing.")
    heartbeat_url = _validate_endpoint_url(metadata["heartbeat_url"], pairing_url=metadata["orinoco_url"])
    metadata["heartbeat_url"] = heartbeat_url

    certificate_path = pairing_dir / "worker-client-cert.pem"
    ca_path = pairing_dir / "worker-ca-cert.pem"
    key_path = directory / "worker-identity-ed25519.pem"
    certificate_pem = _read_owned_file(certificate_path, max_bytes=16 * 1024, private=True)
    ca_pem = _read_owned_file(ca_path, max_bytes=64 * 1024, private=False)
    key_pem = _read_owned_file(key_path, max_bytes=4096, private=True)
    try:
        private_key = serialization.load_pem_private_key(key_pem, password=None)
        certificate = x509.load_pem_x509_certificate(certificate_pem)
        ca_certificate = x509.load_pem_x509_certificate(ca_pem)
    except (ValueError, TypeError, UnsupportedAlgorithm) as exc:
        raise WorkerHeartbeatError("Worker certificate material is invalid.") from exc
    if not isinstance(private_key, Ed25519PrivateKey):
        raise WorkerHeartbeatError("Worker identity key must use Ed25519.")
    public_der = private_key.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    cert_public_der = certificate.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    try:
        ca_public_key = ca_certificate.public_key()
        ca_public_key.verify(certificate.signature, certificate.tbs_certificate_bytes)
        ca_public_key.verify(ca_certificate.signature, ca_certificate.tbs_certificate_bytes)
        san = certificate.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        constraints = ca_certificate.extensions.get_extension_for_class(x509.BasicConstraints).value
    except (x509.ExtensionNotFound, InvalidSignature, ValueError, UnsupportedAlgorithm) as exc:
        raise WorkerHeartbeatError("Worker certificate chain failed its integrity checks.") from exc
    uris = san.get_values_for_type(x509.UniformResourceIdentifier)
    if (
        public_der != cert_public_der
        or uris != [f"urn:orinoco:worker:{metadata['worker_id']}"]
        or not constraints.ca
        or certificate.serial_number != int(metadata["serial_number"])
        or certificate.fingerprint(hashes.SHA256()).hex() != metadata["certificate_fingerprint_sha256"]
        or ca_certificate.fingerprint(hashes.SHA256()).hex() != metadata["ca_fingerprint_sha256"]
    ):
        raise WorkerHeartbeatError("Worker certificate identity does not match the pairing record.")
    now = datetime.now(timezone.utc)
    if certificate.not_valid_before_utc > now or certificate.not_valid_after_utc <= now:
        raise WorkerHeartbeatError("Worker client certificate is not currently valid.")
    return metadata, certificate_path, key_path, ca_path


def _next_sequence(pairing_dir: Path) -> int:
    """Atomically reserve a monotonic sequence; failed sends never reuse a number."""
    lock_path = pairing_dir / ".heartbeat-sequence.lock"
    flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
    descriptor = -1
    temporary: Path | None = None
    try:
        descriptor = os.open(lock_path, flags, 0o600)
        lock_info = os.fstat(descriptor)
        if (
            not stat.S_ISREG(lock_info.st_mode)
            or lock_info.st_nlink != 1
            or lock_info.st_mode & 0o077
            or (hasattr(os, "geteuid") and lock_info.st_uid != os.geteuid())
        ):
            raise WorkerHeartbeatError("Heartbeat sequence lock permissions are unsafe.")
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        sequence_path = pairing_dir / "heartbeat-sequence"
        if sequence_path.exists() or sequence_path.is_symlink():
            raw = _read_owned_file(sequence_path, max_bytes=32, private=True)
            try:
                text = raw.decode("ascii").strip()
                if not re.fullmatch(r"0|[1-9][0-9]{0,18}", text):
                    raise ValueError("invalid sequence")
                previous = int(text)
            except (UnicodeDecodeError, ValueError) as exc:
                raise WorkerHeartbeatError("Heartbeat sequence state is invalid; refusing to reset it.") from exc
        else:
            previous = 0
        if previous >= _MAX_SEQUENCE:
            raise WorkerHeartbeatError("Heartbeat sequence has reached its safe limit.")
        sequence = previous + 1
        fd, name = tempfile.mkstemp(prefix=".heartbeat-sequence-", dir=pairing_dir)
        temporary = Path(name)
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="ascii") as stream:
            stream.write(str(sequence) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, sequence_path)
        temporary = None
        directory_fd = os.open(pairing_dir, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
        return sequence
    except WorkerHeartbeatError:
        raise
    except OSError as exc:
        raise WorkerHeartbeatError("Heartbeat sequence could not be persisted safely.") from exc
    finally:
        if temporary is not None:
            try:
                temporary.unlink()
            except FileNotFoundError:
                pass
        if descriptor >= 0:
            try:
                fcntl.flock(descriptor, fcntl.LOCK_UN)
            finally:
                os.close(descriptor)


def send_authenticated_heartbeat(
    *,
    state_dir: Path,
    snapshot: dict[str, Any],
    opener: Any | None = None,
) -> WorkerHeartbeatResult | None:
    """Send a fixed-schema heartbeat over HTTPS with the paired client certificate.

    Returns None for a worker that has not been paired/configured for remote
    monitoring. No local inventory fields are uploaded.
    """
    pairing_dir = Path(state_dir) / "pairing"
    if not pairing_dir.exists() and not pairing_dir.is_symlink():
        return None
    metadata, certificate_path, key_path, ca_path = _load_pairing(Path(state_dir))
    heartbeat_url = metadata["heartbeat_url"]
    sequence = _next_sequence(pairing_dir)
    observed_value = snapshot.get("observed_at")
    if not isinstance(observed_value, str):
        raise WorkerHeartbeatError("Local heartbeat observation time is missing.")
    try:
        observed_at = int(datetime.fromisoformat(observed_value).timestamp())
    except (ValueError, OverflowError) as exc:
        raise WorkerHeartbeatError("Local heartbeat observation time is invalid.") from exc

    wings_state = snapshot.get("wings_service_state", "unknown")
    service_state = "active"
    timer_state = _read_timer_state()
    self_check = "pass" if snapshot.get("schema_version") == 1 else "fail"
    payload = {
        "protocol_version": 1,
        "host_id": metadata["host_id"],
        "installation_id": metadata["installation_id"],
        "worker_id": metadata["worker_id"],
        "request_id": os.urandom(16).hex(),
        "sequence": sequence,
        "observed_at": observed_at,
        "worker_version": str(snapshot.get("worker_version", "unknown"))[:32],
        "service_state": service_state,
        "timer_state": timer_state,
        "self_check": self_check,
    }
    if wings_state not in {"active", "inactive", "failed", "unknown", "activating", "deactivating", "unsupported"}:
        payload["self_check"] = "fail"

    request = urllib.request.Request(
        heartbeat_url + "/api/host-worker/v1/heartbeat",
        data=json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8"),
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    if opener is None:
        context = ssl.create_default_context()
        try:
            context.load_cert_chain(certfile=str(certificate_path), keyfile=str(key_path))
        except (OSError, ssl.SSLError) as exc:
            raise WorkerHeartbeatError("Worker client certificate could not be loaded for mTLS.") from exc
        opener = urllib.request.build_opener(
            _NoRedirect(),
            urllib.request.HTTPSHandler(context=context),
        )
    try:
        with opener.open(request, timeout=10) as response:
            if response.getcode() != 200:
                raise WorkerHeartbeatError("Orinoco rejected the authenticated heartbeat.")
            response_data = response.read(_MAX_RESPONSE_BYTES + 1)
    except urllib.error.HTTPError as exc:
        raise WorkerHeartbeatError(f"Authenticated heartbeat failed with HTTP {exc.code}.") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise WorkerHeartbeatError("Could not establish the authenticated heartbeat connection.") from exc
    if len(response_data) > _MAX_RESPONSE_BYTES:
        raise WorkerHeartbeatError("Heartbeat acknowledgement exceeded its size limit.")
    try:
        result = json.loads(response_data)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise WorkerHeartbeatError("Orinoco returned an invalid heartbeat acknowledgement.") from exc
    if (
        not isinstance(result, dict)
        or result.get("host_id") != metadata["host_id"]
        or result.get("worker_id") != metadata["worker_id"]
        or result.get("sequence") != sequence
        or result.get("status") != "paired"
        or not isinstance(result.get("received_at"), str)
    ):
        raise WorkerHeartbeatError("Orinoco heartbeat acknowledgement did not match this worker.")
    return WorkerHeartbeatResult(
        host_id=metadata["host_id"],
        worker_id=metadata["worker_id"],
        sequence=sequence,
        received_at=result["received_at"],
    )


def _read_timer_state() -> str:
    """Read only the fixed Host Worker timer unit."""
    systemctl = shutil.which("systemctl")
    if not systemctl:
        return "unknown"
    import subprocess
    try:
        result = subprocess.run(
            [systemctl, "show", "orinoco-host-worker.timer", "--property=ActiveState", "--value"],
            check=False,
            capture_output=True,
            text=True,
            timeout=3,
            env={"PATH": "/usr/bin:/bin"},
        )
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"
    state = result.stdout.strip() if result.returncode == 0 else ""
    return state if state in {"active", "inactive", "failed"} else "unknown"
