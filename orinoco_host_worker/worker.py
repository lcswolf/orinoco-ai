"""Bounded local host heartbeat for the standalone Orinoco worker.

This bootstrap release is read-only and writes a private local heartbeat file.
It does not communicate remotely, run repair actions, or collect arbitrary logs.
"""
from __future__ import annotations

import argparse
import getpass
import sys
import json
import os
import platform
import shutil
import socket
import stat
import subprocess
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import __version__
from .resources import recommend_capacity

DEFAULT_STATE_DIR = Path("/var/lib/orinoco-host-worker")
MAX_RECORD_BYTES = 4096


def _read_os_release(path: Path = Path("/etc/os-release")) -> tuple[str, str]:
    values: dict[str, str] = {}
    try:
        for line in path.read_text(encoding="utf-8").splitlines()[:100]:
            key, separator, value = line.partition("=")
            if separator and key in {"ID", "VERSION_ID"}:
                values[key] = value.strip().strip('"').strip("'")[:64]
    except OSError:
        return "unknown", "unknown"
    return values.get("ID", "unknown"), values.get("VERSION_ID", "unknown")


def _memory_bytes(path: Path = Path("/proc/meminfo")) -> int | None:
    try:
        for line in path.read_text(encoding="ascii").splitlines()[:100]:
            if line.startswith("MemTotal:"):
                parts = line.split()
                value = int(parts[1]) * 1024
                return value if 0 <= value <= (1 << 60) else None
    except (OSError, ValueError, IndexError):
        return None
    return None



def _memory_available_bytes(path: Path = Path("/proc/meminfo")) -> int | None:
    try:
        for line in path.read_text(encoding="ascii").splitlines()[:100]:
            if line.startswith("MemAvailable:"):
                value = int(line.split()[1]) * 1024
                return value if 0 <= value <= (1 << 60) else None
    except (OSError, ValueError, IndexError):
        return None
    return None


def _load_1m() -> float | None:
    try:
        value = os.getloadavg()[0]
        return value if 0 <= value < 1_000_000 else None
    except (AttributeError, OSError):
        return None

def _uptime_seconds(path: Path = Path("/proc/uptime")) -> int | None:
    try:
        value = float(path.read_text(encoding="ascii").split()[0])
        return int(value) if 0 <= value <= 10 * 365 * 86400 else None
    except (OSError, ValueError, IndexError):
        return None


def _wings_state() -> str:
    """Read only the fixed Wings service state; never accept a caller-supplied unit."""
    systemctl = shutil.which("systemctl")
    if not systemctl:
        return "unsupported"
    try:
        result = subprocess.run(
            [systemctl, "show", "wings.service", "--property=ActiveState", "--value"],
            check=False, capture_output=True, text=True, timeout=3, env={"PATH": "/usr/bin:/bin"},
        )
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"
    state = result.stdout.strip() if result.returncode == 0 else ""
    return state if state in {"active", "inactive", "failed", "activating", "deactivating"} else "unknown"


def _boot_id(path: Path = Path("/proc/sys/kernel/random/boot_id")) -> str | None:
    """Read the kernel boot UUID used only to prove a disposable VM reboot."""
    try:
        value = path.read_text(encoding="ascii").strip().lower()
        return str(uuid.UUID(value)) if len(value) <= 64 else None
    except (OSError, ValueError, UnicodeError):
        return None


def collect_snapshot(*, now: datetime | None = None) -> dict[str, Any]:
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None or current.utcoffset() is None:
        raise ValueError("Heartbeat time must include a timezone.")
    os_id, os_version = _read_os_release()
    disk = shutil.disk_usage("/")
    cpu_count = max(1, min(4096, os.cpu_count() or 1))
    memory_total = _memory_bytes()
    memory_available = _memory_available_bytes()
    load_1m = _load_1m()
    record: dict[str, Any] = {
        "schema_version": 1,
        "worker_version": __version__,
        "observed_at": current.astimezone(timezone.utc).isoformat(),
        "hostname": socket.gethostname()[:128],
        "os_id": os_id,
        "os_version": os_version,
        "architecture": platform.machine()[:64],
        "python_version": platform.python_version()[:32],
        "uptime_seconds": _uptime_seconds(),
        "boot_id": _boot_id(),
        "cpu_count": cpu_count,
        "cpu_load_1m": load_1m,
        "memory_total_bytes": memory_total,
        "memory_available_bytes": memory_available,
        "root_disk_total_bytes": disk.total,
        "root_disk_free_bytes": disk.free,
        "wings_service_state": _wings_state(),
    }
    if memory_total is not None and memory_total > 0 and memory_available is not None:
        record["capacity_recommendation"] = recommend_capacity(
            memory_total_bytes=memory_total,
            memory_available_bytes=min(memory_available, memory_total),
            cpu_count=cpu_count,
            disk_total_bytes=disk.total,
            disk_free_bytes=disk.free,
            load_1m=load_1m,
        )
    return record


def write_snapshot(state_dir: Path = DEFAULT_STATE_DIR, *, now: datetime | None = None) -> Path:
    """Atomically write a bounded owner-only snapshot without following symlinks."""
    state_dir = Path(state_dir)
    if not state_dir.is_absolute():
        raise ValueError("State directory must be absolute.")
    state_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    if state_dir.is_symlink():
        raise OSError("State directory must not be a symlink.")
    target = state_dir / "heartbeat.json"
    if target.is_symlink():
        raise OSError("Heartbeat target must not be a symlink.")
    payload = json.dumps(collect_snapshot(now=now), separators=(",", ":"), sort_keys=True).encode("utf-8")
    if len(payload) > MAX_RECORD_BYTES:
        raise ValueError("Heartbeat record exceeded its size limit.")
    fd, temporary_name = tempfile.mkstemp(prefix=".heartbeat-", dir=state_dir)
    temporary = Path(temporary_name)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        if target.is_symlink():
            raise OSError("Heartbeat target must not be a symlink.")
        os.replace(temporary, target)
    finally:
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass
    return target


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Orinoco Host Worker local operations.")
    parser.add_argument("--state-dir", type=Path, default=DEFAULT_STATE_DIR)
    parser.add_argument(
        "--prepare-pairing",
        action="store_true",
        help="create/reuse a host-local identity key and print its public CSR for enrolment",
    )
    parser.add_argument(
        "--pair",
        action="store_true",
        help="redeem a one-time Orinoco enrolment token and store the returned client certificate",
    )
    parser.add_argument(
        "--orinoco-url",
        type=str,
        help="HTTPS Orinoco origin URL used with --pair",
    )
    parser.add_argument(
        "--ca-fingerprint",
        type=str,
        help="expected SHA-256 fingerprint of the Orinoco CA shown in the admin UI",
    )
    parser.add_argument(
        "--heartbeat-url",
        type=str,
        help="separate HTTPS worker-only hostname used for authenticated heartbeats",
    )
    args = parser.parse_args(argv)
    if args.pair and args.prepare_pairing:
        parser.error("--pair and --prepare-pairing cannot be used together.")
    if args.pair and not args.orinoco_url:
        parser.error("--orinoco-url is required with --pair.")
    if args.orinoco_url and not args.pair:
        parser.error("--orinoco-url can only be used with --pair.")
    if args.pair and not args.ca_fingerprint:
        parser.error("--ca-fingerprint is required with --pair.")
    if args.ca_fingerprint and not args.pair:
        parser.error("--ca-fingerprint can only be used with --pair.")
    if args.heartbeat_url and not args.pair:
        parser.error("--heartbeat-url can only be used with --pair.")
    try:
        if args.pair:
            if not sys.stdin.isatty():
                raise RuntimeError("Pairing token must be entered interactively; do not pass it as a command-line argument.")
            from .pairing import pair_worker
            token = getpass.getpass("One-time Orinoco enrolment token: ")
            result = pair_worker(
                orinoco_url=args.orinoco_url,
                token=token,
                state_dir=args.state_dir,
                expected_ca_fingerprint_sha256=args.ca_fingerprint,
                heartbeat_url=args.heartbeat_url,
            )
            print(f"Host Worker paired: {result.host_id}")
            print(f"Worker ID: {result.worker_id}")
            print(f"Client certificate expires: {result.not_after}")
            print("Client certificate and public CA certificate stored in the private worker state directory.")
            if args.heartbeat_url:
                print("Dedicated mTLS heartbeat endpoint configured; the worker timer will begin sending bounded status heartbeats.")
            else:
                print("No heartbeat endpoint configured; the worker remains local-only until an administrator supplies the dedicated worker URL.")
            print("Pairing is complete; the worker is not Verified until Test Centre checks pass.")
            return 0
        if args.prepare_pairing:
            from .identity import WorkerIdentityError, prepare_worker_identity
            identity = prepare_worker_identity(args.state_dir)
            print(f"Worker ID: {identity.worker_id}")
            print(identity.csr_pem.decode("ascii"), end="")
            return 0
        target = write_snapshot(args.state_dir)
        try:
            snapshot = json.loads(target.read_text(encoding="utf-8"))
            from .heartbeat import WorkerHeartbeatError, renew_worker_certificate_if_due, send_authenticated_heartbeat
            try:
                if renew_worker_certificate_if_due(state_dir=args.state_dir):
                    print("Worker client certificate renewed successfully.")
            except WorkerHeartbeatError:
                # Renewal failures are retried with a bounded cooldown. The
                # current certificate remains usable until its expiry.
                print("Worker certificate renewal deferred; retry will occur after the local cooldown.", file=sys.stderr)
            delivered = send_authenticated_heartbeat(state_dir=args.state_dir, snapshot=snapshot)
        except RuntimeError:
            raise
        except (OSError, ValueError, TypeError) as exc:
            raise RuntimeError("Heartbeat delivery failed safely.") from exc
        if delivered is not None:
            print(f"Authenticated heartbeat delivered: sequence {delivered.sequence}")
            return 0
    except (OSError, ValueError, RuntimeError) as exc:
        # Do not print environment values or collected diagnostic contents.
        operation = "pairing" if args.pair else "identity preparation" if args.prepare_pairing else "heartbeat"
        if args.pair and str(exc) == "Pairing token must be entered interactively; do not pass it as a command-line argument.":
            print("Pairing token must be entered interactively; do not pass it as a command-line argument.", file=sys.stderr)
        else:
            print(f"Host worker {operation} failed: {type(exc).__name__}", file=sys.stderr)
        return 1
    print(f"Host worker heartbeat written: {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
