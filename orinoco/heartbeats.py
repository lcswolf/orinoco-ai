"""Small, privacy-safe heartbeat files for supervised Orinoco workers.

Heartbeats contain only a fixed component name, status, UTC timestamps and process identity.
They never include job IDs, user data, provider responses or exception text.
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import stat
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DEFAULT_HEARTBEAT_DIR = Path("/tmp/orinoco-heartbeats")
MAX_HEARTBEAT_BYTES = 2048
_COMPONENT = re.compile(r"[a-z][a-z0-9_-]{0,31}")
_STATES = {"pass", "warning", "fail"}
_DISCORD_QUEUE_METRICS = {"queue_depth", "oldest_wait_seconds", "processing_seconds"}
_PROCESS_STARTED_AT = datetime.now(timezone.utc)


def _directory() -> Path:
    raw = os.environ.get("ORINOCO_HEARTBEAT_DIR", str(DEFAULT_HEARTBEAT_DIR)).strip()
    path = Path(raw)
    if not path.is_absolute():
        raise ValueError("Heartbeat directory must be an absolute path.")
    return path


def _target(component: str, directory: Path | None = None) -> Path:
    if not isinstance(component, str) or not _COMPONENT.fullmatch(component):
        raise ValueError("Invalid heartbeat component.")
    return (directory or _directory()) / f"{component}.json"


def write_heartbeat(
    component: str,
    status: str = "pass",
    *,
    now: datetime | None = None,
    directory: Path | None = None,
    details: dict[str, int | float] | None = None,
) -> None:
    """Atomically write one bounded, owner-only heartbeat."""
    if not isinstance(status, str) or status not in _STATES:
        raise ValueError("Invalid heartbeat status.")
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None or current.utcoffset() is None:
        raise ValueError("Heartbeat timestamp must include a timezone.")
    target = _target(component, directory)
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if target.parent.is_symlink() or target.is_symlink():
        raise OSError("Heartbeat paths must not be symbolic links.")
    record: dict[str, Any] = {
        "component": component,
        "status": status,
        "observed_at": current.astimezone(timezone.utc).isoformat(),
        "process_started_at": _PROCESS_STARTED_AT.isoformat(),
    }
    if details is not None:
        if component != "discord_queue" or not isinstance(details, dict) or set(details) - _DISCORD_QUEUE_METRICS:
            raise ValueError("Unsupported heartbeat details.")
        for key, value in details.items():
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 86400:
                raise ValueError("Invalid Discord queue metric.")
            record[key] = round(value, 1) if isinstance(value, float) else value
    payload = json.dumps(record, separators=(",", ":")).encode("utf-8")
    if len(payload) > MAX_HEARTBEAT_BYTES:
        raise ValueError("Heartbeat exceeded its size limit.")
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=".orinoco-heartbeat-", dir=target.parent
    )
    temporary = Path(temporary_name)
    try:
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        if target.is_symlink():
            raise OSError("Heartbeat path must not be a symbolic link.")
        os.replace(temporary, target)
    finally:
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass


def read_heartbeat(
    component: str,
    *,
    now: datetime | None = None,
    directory: Path | None = None,
) -> dict[str, Any]:
    """Read one heartbeat as a safe health observation; absent data is unknown."""
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None or current.utcoffset() is None:
        raise ValueError("Heartbeat clock must include a timezone.")
    target = _target(component, directory)
    unknown = {
        "name": f"worker.{component}",
        "status": "unknown",
        "observed_at": current.astimezone(timezone.utc).isoformat(),
    }
    try:
        metadata = target.lstat()
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_size > MAX_HEARTBEAT_BYTES:
            return unknown
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
        descriptor = os.open(target, flags)
        try:
            opened = os.fstat(descriptor)
            if not stat.S_ISREG(opened.st_mode) or opened.st_size > MAX_HEARTBEAT_BYTES:
                return unknown
            raw = os.read(descriptor, MAX_HEARTBEAT_BYTES + 1)
        finally:
            os.close(descriptor)
        if len(raw) > MAX_HEARTBEAT_BYTES:
            return unknown
        payload: Any = json.loads(raw.decode("utf-8"))
        if not isinstance(payload, dict) or payload.get("component") != component:
            return unknown
        status = payload.get("status")
        timestamp = payload.get("observed_at")
        if not isinstance(status, str) or status not in _STATES or not isinstance(timestamp, str):
            return unknown
        parsed = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            return unknown
        parsed = parsed.astimezone(timezone.utc)
        if parsed > current.astimezone(timezone.utc):
            return unknown
        result: dict[str, Any] = {
            "name": f"worker.{component}",
            "status": status,
            "observed_at": parsed.isoformat(),
        }
        process_started = payload.get("process_started_at")
        if isinstance(process_started, str) and len(process_started) <= 64:
            try:
                process_time = datetime.fromisoformat(process_started.replace("Z", "+00:00"))
                if process_time.tzinfo is not None and process_time.utcoffset() is not None:
                    process_time = process_time.astimezone(timezone.utc)
                    if process_time <= current.astimezone(timezone.utc) and process_time <= parsed:
                        result["process_started_at"] = process_time.isoformat()
                        result["process_age_seconds"] = max(
                            0, int((current.astimezone(timezone.utc) - process_time).total_seconds())
                        )
            except ValueError:
                pass
        if component == "discord_queue":
            for key in _DISCORD_QUEUE_METRICS:
                value = payload.get(key)
                if isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value <= 86400:
                    result[key] = value
        return result
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError):
        return unknown


def expected_worker_components(environ: dict[str, str] | None = None) -> tuple[str, ...]:
    """Return only enabled optional workers; disabled integrations are not unhealthy."""
    values = environ if environ is not None else os.environ
    expected: list[str] = []
    if environ is None:
        from orinoco.runtime_settings import get_runtime_setting
        backup_enabled = bool(get_runtime_setting("backups.enabled"))
    else:
        backup_enabled = values.get("ORINOCO_BACKUP_ENABLED", "false").strip().lower() == "true"
    if backup_enabled:
        expected.append("backup_scheduler")
    if environ is None:
        from orinoco.runtime_settings import get_runtime_setting
        monitoring_enabled = (
            bool(get_runtime_setting("modules.hosting_support"))
            and bool(get_runtime_setting("modules.hosting_monitoring"))
        )
    else:
        monitoring_enabled = (
            values.get("ENABLE_HOSTING_SUPPORT", "false").strip().lower() in {"true", "1", "yes", "on"}
            and values.get("ENABLE_HOSTING_MONITORING", "false").strip().lower() in {"true", "1", "yes", "on"}
        )
    if monitoring_enabled:
        expected.append("hosting_monitoring")
    if environ is None:
        from orinoco.runtime_settings import get_runtime_setting
        from orinoco.discord.credentials import discord_bot_token_configured

        discord_enabled = bool(get_runtime_setting("modules.discord"))
        try:
            token_configured = discord_bot_token_configured()
        except (OSError, sqlite3.Error, RuntimeError, ValueError):
            # A watchdog with an unavailable database must not crash while
            # checking worker expectations. The database health probe reports
            # the underlying storage failure separately.
            token_configured = bool(values.get("DISCORD_TOKEN", "").strip())
    else:
        discord_enabled = values.get("ENABLE_DISCORD", "false").strip().lower() in {
            "true", "1", "yes", "on"
        }
        token_configured = bool(values.get("DISCORD_TOKEN", "").strip())
    if discord_enabled and token_configured:
        expected.extend(("discord", "discord_queue"))
        if environ is None:
            from orinoco.runtime_settings import get_runtime_setting

            status_posts_enabled = (
                bool(get_runtime_setting("modules.hosting_support"))
                and bool(get_runtime_setting("discord.status_posts_enabled"))
            )
        else:
            status_posts_enabled = (
                values.get("ENABLE_HOSTING_SUPPORT", "false").strip().lower() in {"true", "1", "yes", "on"}
                and values.get("ORINOCO_DISCORD_STATUS_POSTS_ENABLED", "false").strip().lower() in {"true", "1", "yes", "on"}
            )
        if status_posts_enabled:
            expected.append("discord_status_posts")
    return tuple(expected)


def read_expected_heartbeats(
    *,
    now: datetime | None = None,
    directory: Path | None = None,
    environ: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    """Read configured worker heartbeats, including unknown when one is missing."""
    return [
        read_heartbeat(component, now=now, directory=directory)
        for component in expected_worker_components(environ)
    ]


def discord_queue_status(
    worker_running: bool,
    queue_depth: int,
    queue_capacity: int,
    oldest_wait_seconds: float = 0.0,
    processing_seconds: float = 0.0,
) -> str:
    """Classify Discord queue-worker liveness and bounded queue pressure."""
    if (
        not isinstance(worker_running, bool)
        or isinstance(queue_depth, bool)
        or not isinstance(queue_depth, int)
        or isinstance(queue_capacity, bool)
        or not isinstance(queue_capacity, int)
        or queue_depth < 0
        or queue_capacity < 1
        or queue_depth > queue_capacity
        or isinstance(oldest_wait_seconds, bool)
        or not isinstance(oldest_wait_seconds, (int, float))
        or not 0 <= oldest_wait_seconds <= 86400
        or isinstance(processing_seconds, bool)
        or not isinstance(processing_seconds, (int, float))
        or not 0 <= processing_seconds <= 86400
    ):
        raise ValueError("Invalid Discord queue health values.")
    if not worker_running:
        return "fail"
    if (
        queue_depth >= max(1, queue_capacity - 2)
        or oldest_wait_seconds >= 120
        or processing_seconds >= 300
    ):
        return "warning"
    return "pass"
