"""Bounded mTLS heartbeat sender for the standalone Host Worker.

Only fixed health-state fields are sent. Host inventory snapshots and local
capacity details remain local and are not uploaded by this transport.
"""
from __future__ import annotations

import fcntl
import json
import os
import re
import secrets
import ssl
import stat
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable

from .pairing import _NoRedirect, _validate_orinoco_url

_MAX_RESPONSE_BYTES = 8 * 1024
_MAX_METADATA_BYTES = 8 * 1024
_MAX_SEQUENCE_BYTES = 128


class WorkerHeartbeatError(RuntimeError):
    """Worker could not safely send its bounded heartbeat."""


def _read_private_json(path: Path, *, maximum: int) -> dict[str, object]:
    try:
        descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    except OSError as exc:
        raise WorkerHeartbeatError("Worker pairing state is unavailable.") from exc
    try:
        info = os.fstat(descriptor)
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_nlink != 1
            or info.st_mode & 0o077
            or (hasattr(os, "geteuid") and info.st_uid != os.geteuid())
            or info.st_size <= 0
            or info.st_size > maximum
        ):
            raise WorkerHeartbeatError("Worker pairing state permissions are unsafe.")
        with os.fdopen(descriptor, "rb") as stream:
            descriptor = -1
            data = stream.read(maximum + 1)
    finally:
        if descriptor >= 0:
            os.close(descriptor)
    if len(data) > maximum:
        raise WorkerHeartbeatError("Worker pairing state exceeds its size limit.")
    try:
        result = json.loads(data)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise WorkerHeartbeatError("Worker pairing state is invalid.") from exc
    if not isinstance(result, dict):
        raise WorkerHeartbeatError("Worker pairing state is invalid.")
    return result


def _atomic_write_sequence(directory: Path, sequence: int) -> None:
    target = directory / "heartbeat-sequence.json"
    if target.is_symlink():
        raise WorkerHeartbeatError("Heartbeat sequence file must not be a symlink.")
    payload = json.dumps({"sequence": sequence}, separators=(",", ":")).encode("ascii")
    descriptor, temporary_name = tempfile.mkstemp(prefix=".sequence-", dir=directory)
    temporary = Path(temporary_name)
    try:
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        if target.is_symlink():
            raise WorkerHeartbeatError("Heartbeat sequence file changed during update.")
        os.replace(temporary, target)
        directory_fd = os.open(directory, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    finally:
        temporary.unlink(missing_ok=True)


def _next_sequence(directory: Path) -> int:
    lock_path = directory / ".heartbeat.lock"
    flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(lock_path, flags, 0o600)
    except OSError as exc:
        raise WorkerHeartbeatError("Heartbeat sequence lock is unavailable.") from exc
    try:
        info = os.fstat(descriptor)
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_nlink != 1
            or info.st_mode & 0o077
            or (hasattr(os, "geteuid") and info.st_uid != os.geteuid())
        ):
            raise WorkerHeartbeatError("Heartbeat sequence lock permissions are unsafe.")
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        target = directory / "heartbeat-sequence.json"
        if target.exists() or target.is_symlink():
            state = _read_private_json(target, maximum=_MAX_SEQUENCE_BYTES)
            previous = state.get("sequence")
            if isinstance(previous, bool) or not isinstance(previous, int) or previous < 0:
                raise WorkerHeartbeatError("Heartbeat sequence state is invalid.")
        else:
            previous = 0
        if previous >= (1 << 63) - 1:
            raise WorkerHeartbeatError("Heartbeat sequence has reached its safe limit.")
        sequence = previous + 1
        _atomic_write_sequence(directory, sequence)
        return sequence
    finally:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_UN)
        finally:
            os.close(descriptor)


def _unit_state(unit: str) -> str:
    if unit not in {"orinoco-host-worker.service", "orinoco-host-worker.timer"}:
        return "unknown"
    try:
        import shutil
        import subprocess

        systemctl = shutil.which("systemctl")
        if not systemctl:
            return "unknown"
        result = subprocess.run(
            [systemctl, "show", unit, "--property=ActiveState", "--value"],
            check=False,
            capture_output=True,
            text=True,
            timeout=3,
            env={"PATH": "/usr/bin:/bin"},
        )
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"
    state = result.stdout.strip() if result.returncode == 0 else ""
    if state in {"active", "inactive", "failed"}:
        return state
    if state in {"activating", "deactivating", "reloading"}:
        return "active"
    return "unknown"


def send_heartbeat(
    state_dir: Path,
    *,
    now: int | None = None,
    unit_state: Callable[[str], str] = _unit_state,
    opener=None,
) -> dict[str, object]:
    """Send one strictly bounded heartbeat over verified server TLS + client mTLS."""
    directory = Path(state_dir)
    if not directory.is_absolute() or directory.is_symlink():
        raise WorkerHeartbeatError("Worker state directory is invalid.")
    pairing_dir = directory / "pairing"
    if pairing_dir.is_symlink() or not pairing_dir.is_dir():
        raise WorkerHeartbeatError("Worker has not been paired.")
    dir_info = pairing_dir.lstat()
    if (
        not stat.S_ISDIR(dir_info.st_mode)
        or dir_info.st_mode & 0o077
        or (hasattr(os, "geteuid") and dir_info.st_uid != os.geteuid())
    ):
        raise WorkerHeartbeatError("Worker pairing directory permissions are unsafe.")

    metadata = _read_private_json(pairing_dir / "worker-pairing.json", maximum=_MAX_METADATA_BYTES)
    required = ("host_id", "installation_id", "worker_id", "worker_url")
    if any(not isinstance(metadata.get(key), str) or not metadata[key] for key in required):
        raise WorkerHeartbeatError("Worker pairing metadata is incomplete.")
    if isinstance(metadata.get("protocol_version"), bool) or metadata.get("protocol_version") != 1:
        raise WorkerHeartbeatError("Worker pairing protocol version is unsupported.")
    worker_id = str(metadata["worker_id"])
    if not re.fullmatch(r"[0-9a-f]{32}", worker_id):
        raise WorkerHeartbeatError("Worker identity is invalid.")
    worker_url = _validate_orinoco_url(str(metadata["worker_url"]))
    orinoco_url = metadata.get("orinoco_url")
    if not isinstance(orinoco_url, str) or not orinoco_url:
        raise WorkerHeartbeatError("Worker pairing metadata is incomplete.")
    if __import__("urllib.parse", fromlist=["urlsplit"]).urlsplit(worker_url).hostname == __import__(
        "urllib.parse", fromlist=["urlsplit"]
    ).urlsplit(_validate_orinoco_url(orinoco_url)).hostname:
        raise WorkerHeartbeatError("Worker heartbeat URL must use the dedicated Host Worker hostname.")

    certificate_path = pairing_dir / "worker-client-cert.pem"
    key_path = directory / "worker-identity-ed25519.pem"
    for path in (certificate_path, key_path):
        if path.is_symlink():
            raise WorkerHeartbeatError("Worker certificate or private key must not be a symlink.")
        try:
            info = path.lstat()
        except OSError as exc:
            raise WorkerHeartbeatError("Worker certificate or private key is unavailable.") from exc
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_nlink != 1
            or info.st_mode & 0o077
            or (hasattr(os, "geteuid") and info.st_uid != os.geteuid())
            or info.st_size <= 0
            or info.st_size > 16 * 1024
        ):
            raise WorkerHeartbeatError("Worker certificate or private key permissions are unsafe.")

    context = ssl.create_default_context()
    try:
        context.load_cert_chain(certfile=str(certificate_path), keyfile=str(key_path))
    except (OSError, ssl.SSLError) as exc:
        raise WorkerHeartbeatError("Worker mTLS identity could not be loaded.") from exc

    sequence = _next_sequence(pairing_dir)
    observed_at = int(time.time()) if now is None else now
    if isinstance(observed_at, bool) or not isinstance(observed_at, int) or observed_at <= 0:
        raise WorkerHeartbeatError("Heartbeat clock value is invalid.")
    service_state = unit_state("orinoco-host-worker.service")
    timer_state = unit_state("orinoco-host-worker.timer")
    if service_state not in {"active", "inactive", "failed", "unknown"}:
        service_state = "unknown"
    if timer_state not in {"active", "inactive", "failed", "unknown"}:
        timer_state = "unknown"
    payload = {
        "protocol_version": 1,
        "host_id": metadata["host_id"],
        "installation_id": metadata["installation_id"],
        "worker_id": worker_id,
        "request_id": secrets.token_hex(16),
        "sequence": sequence,
        "observed_at": observed_at,
        "worker_version": "0.1.0",
        "service_state": service_state,
        "timer_state": timer_state,
        "self_check": "pass",
    }
    body = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    if len(body) > 4096:
        raise WorkerHeartbeatError("Heartbeat payload exceeds its size limit.")
    request = urllib.request.Request(
        f"{worker_url}/api/host-worker/v1/heartbeat",
        data=body,
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    if opener is None:
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}),
            _NoRedirect(),
            urllib.request.HTTPSHandler(context=context),
        )
    try:
        with opener.open(request, timeout=10) as response:
            if response.getcode() != 200:
                raise WorkerHeartbeatError("Orinoco rejected the Host Worker heartbeat.")
            response_data = response.read(_MAX_RESPONSE_BYTES + 1)
    except urllib.error.HTTPError as exc:
        raise WorkerHeartbeatError(f"Orinoco rejected the Host Worker heartbeat (HTTP {exc.code}).") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise WorkerHeartbeatError("Could not establish an authenticated heartbeat connection to Orinoco.") from exc
    if len(response_data) > _MAX_RESPONSE_BYTES:
        raise WorkerHeartbeatError("Orinoco heartbeat response exceeded its size limit.")
    try:
        result = json.loads(response_data)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise WorkerHeartbeatError("Orinoco returned an invalid heartbeat receipt.") from exc
    if (
        not isinstance(result, dict)
        or result.get("host_id") != metadata["host_id"]
        or result.get("worker_id") != worker_id
        or result.get("sequence") != sequence
        or result.get("status") not in {"paired", "verified"}
    ):
        raise WorkerHeartbeatError("Orinoco heartbeat receipt did not match this worker.")
    return result
