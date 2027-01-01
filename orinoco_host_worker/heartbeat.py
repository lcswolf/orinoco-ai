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
import uuid
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from .pairing import WorkerPairingError, _load_and_validate_certificates

_MAX_METADATA_BYTES = 8192
_MAX_RESPONSE_BYTES = 16 * 1024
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



def _atomic_pairing_write(path: Path, data: bytes, *, mode: int) -> None:
    """Atomically replace one owner-only file inside the verified pairing directory."""
    parent = path.parent
    descriptor = -1
    temporary: Path | None = None
    try:
        fd, name = tempfile.mkstemp(prefix=f".{path.name}.", dir=parent)
        descriptor = fd
        temporary = Path(name)
        os.fchmod(descriptor, mode)
        with os.fdopen(descriptor, "wb") as handle:
            descriptor = -1
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
        directory_fd = os.open(parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    except OSError as exc:
        if descriptor >= 0:
            os.close(descriptor)
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
        raise WorkerHeartbeatError("Worker pairing state could not be updated atomically.") from exc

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
        metadata["heartbeat_url"] = None
        return metadata, Path(), Path(), Path()
    heartbeat_url = _validate_endpoint_url(metadata["heartbeat_url"], pairing_url=metadata["orinoco_url"])
    metadata["heartbeat_url"] = heartbeat_url

    certificate_path = pairing_dir / "worker-client-cert.pem"
    ca_path = pairing_dir / "worker-ca-cert.pem"
    key_path = directory / "worker-identity-ed25519.pem"
    metadata_certificate = metadata.get("client_certificate_pem")
    if metadata_certificate is None:
        # Upgrade older paired workers by recording their existing validated bundle
        # before enabling automatic certificate renewal.
        certificate_pem = _read_owned_file(certificate_path, max_bytes=16 * 1024, private=True)
        try:
            metadata_certificate = certificate_pem.decode("ascii")
        except UnicodeDecodeError as exc:
            raise WorkerHeartbeatError("Worker certificate bundle is not valid ASCII PEM.") from exc
        metadata["client_certificate_pem"] = metadata_certificate
        metadata.setdefault("renewal_attempt_at", None)
        _atomic_pairing_write(
            pairing_dir / "worker-pairing.json",
            json.dumps(metadata, sort_keys=True, separators=(",", ":")).encode("utf-8"),
            mode=0o600,
        )
    if not isinstance(metadata_certificate, str) or not 64 <= len(metadata_certificate) <= 16 * 1024:
        raise WorkerHeartbeatError("Worker pairing certificate metadata is invalid.")
    try:
        certificate_pem = metadata_certificate.encode("ascii")
    except UnicodeEncodeError as exc:
        raise WorkerHeartbeatError("Worker pairing certificate metadata is invalid.") from exc
    try:
        on_disk_certificate = _read_owned_file(certificate_path, max_bytes=16 * 1024, private=True)
    except WorkerHeartbeatError:
        on_disk_certificate = b""
    if on_disk_certificate != certificate_pem:
        # Metadata is committed after the certificate file. If a process stops
        # between the two atomic writes, restore the previous committed bundle.
        _atomic_pairing_write(certificate_path, certificate_pem, mode=0o600)
    ca_pem = _read_owned_file(ca_path, max_bytes=64 * 1024, private=False)
    key_pem = _read_owned_file(key_path, max_bytes=4096, private=True)
    try:
        private_key = serialization.load_pem_private_key(key_pem, password=None)
    except (ValueError, TypeError, UnsupportedAlgorithm) as exc:
        raise WorkerHeartbeatError("Worker identity key is invalid.") from exc
    if not isinstance(private_key, Ed25519PrivateKey):
        raise WorkerHeartbeatError("Worker identity key must use Ed25519.")
    try:
        certificate, ca_fingerprint = _load_and_validate_certificates(
            certificate_pem=certificate_pem,
            ca_certificate_pem=ca_pem,
            worker_id=metadata["worker_id"],
            expected_public_key=private_key.public_key(),
            expected_serial=metadata["serial_number"],
            expected_fingerprint=metadata["certificate_fingerprint_sha256"],
        )
    except (WorkerPairingError, ValueError, TypeError) as exc:
        raise WorkerHeartbeatError("Worker certificate chain failed its integrity checks.") from exc
    if ca_fingerprint != metadata["ca_fingerprint_sha256"]:
        raise WorkerHeartbeatError("Worker CA fingerprint does not match the pairing record.")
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



def renew_worker_certificate_if_due(
    *,
    state_dir: Path,
    opener: Any | None = None,
    renewal_window: timedelta = timedelta(hours=6),
    retry_interval: timedelta = timedelta(minutes=15),
) -> bool:
    """Renew a 24-hour worker certificate over its existing verified mTLS session.

    Renewal is attempted inside the final six hours, with a local 15-minute
    retry cooldown. The current certificate remains active until the new bundle
    and metadata have both been committed on the worker.
    """
    if not isinstance(renewal_window, timedelta) or renewal_window <= timedelta(0) or renewal_window > timedelta(hours=12):
        raise ValueError("Certificate renewal window must be between zero and twelve hours.")
    if not isinstance(retry_interval, timedelta) or retry_interval <= timedelta(0) or retry_interval > timedelta(hours=1):
        raise ValueError("Certificate renewal retry interval is invalid.")
    metadata, certificate_path, key_path, ca_path = _load_pairing(Path(state_dir))
    if metadata["heartbeat_url"] is None:
        return False
    now = datetime.now(timezone.utc)
    try:
        not_after = datetime.fromisoformat(metadata["not_after"])
    except (TypeError, ValueError) as exc:
        raise WorkerHeartbeatError("Worker certificate expiry metadata is invalid.") from exc
    if not_after.tzinfo is None or not_after.utcoffset() is None:
        raise WorkerHeartbeatError("Worker certificate expiry metadata must be timezone-aware.")
    if not_after - now > renewal_window:
        return False
    last_attempt = metadata.get("renewal_attempt_at")
    if isinstance(last_attempt, str):
        try:
            last_attempt_at = datetime.fromisoformat(last_attempt)
        except ValueError:
            last_attempt_at = None
        if last_attempt_at is not None and last_attempt_at.tzinfo is not None and now - last_attempt_at < retry_interval:
            return False

    metadata["renewal_attempt_at"] = now.isoformat()
    pairing_dir = Path(state_dir) / "pairing"
    _atomic_pairing_write(
        pairing_dir / "worker-pairing.json",
        json.dumps(metadata, sort_keys=True, separators=(",", ":")).encode("utf-8"),
        mode=0o600,
    )

    from .identity import WorkerIdentityError, prepare_worker_identity
    try:
        # Read and validate the existing key before asking the identity helper
        # for a CSR. It must never generate a replacement key during renewal.
        key_pem = _read_owned_file(key_path, max_bytes=4096, private=True)
        private_key = serialization.load_pem_private_key(key_pem, password=None)
        if not isinstance(private_key, Ed25519PrivateKey):
            raise WorkerHeartbeatError("Worker identity key is invalid.")
        identity = prepare_worker_identity(Path(state_dir))
        if identity.worker_id != metadata["worker_id"]:
            raise WorkerHeartbeatError("Worker identity changed; certificate renewal is not permitted.")
    except (WorkerIdentityError, ValueError, TypeError, UnsupportedAlgorithm) as exc:
        raise WorkerHeartbeatError("Worker identity could not prepare a renewal request safely.") from exc

    request = urllib.request.Request(
        metadata["heartbeat_url"] + "/api/host-worker/v1/renew",
        data=json.dumps({"csr_pem": identity.csr_pem.decode("ascii")}, separators=(",", ":")).encode("utf-8"),
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    if opener is None:
        context = ssl.create_default_context()
        try:
            context.load_cert_chain(certfile=str(certificate_path), keyfile=str(key_path))
        except (OSError, ssl.SSLError) as exc:
            raise WorkerHeartbeatError("Current worker certificate could not be loaded for renewal mTLS.") from exc
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}), _NoRedirect(), urllib.request.HTTPSHandler(context=context)
        )
    try:
        with opener.open(request, timeout=15) as response:
            if response.getcode() != 200:
                raise WorkerHeartbeatError("Orinoco rejected the worker certificate renewal.")
            response_data = response.read(_MAX_RESPONSE_BYTES + 1)
    except urllib.error.HTTPError as exc:
        raise WorkerHeartbeatError(f"Worker certificate renewal failed with HTTP {exc.code}.") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise WorkerHeartbeatError("Could not establish the certificate renewal connection.") from exc
    if len(response_data) > _MAX_RESPONSE_BYTES:
        raise WorkerHeartbeatError("Worker certificate renewal response exceeded its size limit.")
    try:
        result = json.loads(response_data)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise WorkerHeartbeatError("Orinoco returned an invalid certificate renewal response.") from exc
    required = ("host_id", "installation_id", "worker_id", "serial_number", "fingerprint_sha256",
                "certificate_pem", "ca_certificate_pem")
    if not isinstance(result, dict) or any(not isinstance(result.get(key), str) or not result[key] for key in required):
        raise WorkerHeartbeatError("Orinoco certificate renewal response is incomplete.")
    if result["host_id"] != metadata["host_id"] or result["installation_id"] != metadata["installation_id"] or result["worker_id"] != metadata["worker_id"]:
        raise WorkerHeartbeatError("Orinoco certificate renewal response belongs to another worker.")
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
    except (UnicodeError, WorkerPairingError, ValueError, TypeError) as exc:
        raise WorkerHeartbeatError("Renewed worker certificate failed its chain and identity checks.") from exc
    if ca_fingerprint != metadata["ca_fingerprint_sha256"]:
        raise WorkerHeartbeatError("Renewed worker certificate is not signed by the pinned offline root.")

    # Commit the certificate file first. Metadata is the recovery journal: if
    # the process stops before its atomic replacement, _load_pairing restores
    # the last committed certificate from metadata on the next timer run.
    _atomic_pairing_write(certificate_path, certificate_pem, mode=0o600)
    metadata.update({
        "serial_number": str(certificate.serial_number),
        "certificate_fingerprint_sha256": result["fingerprint_sha256"],
        "not_after": certificate.not_valid_after_utc.isoformat(),
        "client_certificate_pem": result["certificate_pem"],
        "renewal_attempt_at": None,
    })
    _atomic_pairing_write(
        pairing_dir / "worker-pairing.json",
        json.dumps(metadata, sort_keys=True, separators=(",", ":")).encode("utf-8"),
        mode=0o600,
    )
    return True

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
    if metadata["heartbeat_url"] is None:
        return None
    heartbeat_url = metadata["heartbeat_url"]
    sequence = _next_sequence(pairing_dir)
    observed_value = snapshot.get("observed_at")
    if not isinstance(observed_value, str):
        raise WorkerHeartbeatError("Local heartbeat observation time is missing.")
    try:
        observed_at = int(datetime.fromisoformat(observed_value).timestamp())
    except (ValueError, OverflowError) as exc:
        raise WorkerHeartbeatError("Local heartbeat observation time is invalid.") from exc

    raw_boot_id = snapshot.get("boot_id")
    try:
        boot_id = str(uuid.UUID(raw_boot_id)) if isinstance(raw_boot_id, str) else None
    except ValueError:
        boot_id = None
    if boot_id is None:
        raise WorkerHeartbeatError("Kernel boot identity is unavailable; reboot acceptance cannot be proven.")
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
        "boot_id": boot_id,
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
            urllib.request.ProxyHandler({}),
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
        or result.get("status") not in {"paired", "verified"}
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