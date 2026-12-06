"""Append-only audit records for customer-requested server actions.

The SQLite event stream is authoritative. A redacted JSONL mirror is written for
operations and support; mirror failures never roll back a committed audit event.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import stat
import threading
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Any

from orinoco.db import _database, get_database_path

_ALLOWED_SOURCES = {"discord_dm", "discord_guild", "admin_ui", "system"}
_ALLOWED_STATUSES = {
    "requested", "awaiting_confirmation", "executing", "succeeded",
    "failed", "cancelled", "rejected", "unavailable",
}
_ALLOWED_CONFIRMATION = {"not_required", "pending", "confirmed", "declined"}
_ALLOWED_VERIFICATION = {"not_checked", "verified", "unverified", "failed"}
_SAFE_CODE = re.compile(r"^[a-z][a-z0-9_.-]{0,79}$")
_SAFE_IDENTIFIER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_LOG_LOCK = threading.Lock()
_LOG_MAX_BYTES = 5 * 1024 * 1024
_LOG_BACKUPS = 4


class ActionAuditError(ValueError):
    """Raised when an action audit event is malformed."""


def _clean_summary(value: str | None) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ActionAuditError("Action result summary must be text.")
    # Summaries are intentionally short, single-line operator/customer-facing
    # descriptions. Never accept raw messages, prompts, tracebacks or payloads.
    cleaned = " ".join("".join(ch for ch in value if ch.isprintable()).split())
    if len(cleaned) > 500:
        raise ActionAuditError("Action result summary is too long.")
    if re.search(r"(?i)(token|password|secret|api[_ -]?key)\s*[:=]", cleaned):
        raise ActionAuditError("Action result summary contains a credential-like value.")
    return cleaned or None


def _log_path() -> Path:
    configured = os.environ.get("ORINOCO_ACTION_LOG_PATH", "").strip()
    if configured:
        return Path(configured)
    return get_database_path().parent / "logs" / "orinoco-actions.jsonl"


def _rotate_log(path: Path) -> None:
    try:
        current_size = path.stat(follow_symlinks=False).st_size
    except FileNotFoundError:
        return
    if current_size < _LOG_MAX_BYTES:
        return
    oldest = path.with_name(path.name + f".{_LOG_BACKUPS}")
    try:
        oldest.unlink(missing_ok=True)
    except OSError:
        pass
    for index in range(_LOG_BACKUPS - 1, 0, -1):
        source = path.with_name(path.name + f".{index}")
        target = path.with_name(path.name + f".{index + 1}")
        if source.exists() and not source.is_symlink():
            os.replace(source, target)
    if not path.is_symlink():
        os.replace(path, path.with_name(path.name + ".1"))


def _write_jsonl_mirror(event: dict[str, Any]) -> None:
    path = _log_path()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        path.parent.chmod(0o700)
    except OSError:
        pass
    if path.is_symlink():
        raise OSError("Action log path must not be a symbolic link.")
    encoded = (json.dumps(event, ensure_ascii=True, separators=(",", ":")) + "\n").encode("utf-8")
    with _LOG_LOCK:
        _rotate_log(path)
        flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT
        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW
        descriptor = os.open(path, flags, 0o600)
        try:
            os.fchmod(descriptor, 0o600)
            os.write(descriptor, encoded)
        finally:
            os.close(descriptor)


def record_action_event(
    *,
    operation: str,
    source: str,
    status: str,
    actor_user_id: int | None = None,
    discord_user_id: str | None = None,
    server_identifier: str | None = None,
    action_ref: str | None = None,
    approval_id: str | None = None,
    confirmation_state: str = "not_required",
    result_summary: str | None = None,
    error_code: str | None = None,
    verification_status: str = "not_checked",
    database_path: Path | None = None,
) -> dict[str, Any]:
    """Persist one immutable action lifecycle event and mirror its safe fields."""
    if not isinstance(operation, str) or not _SAFE_CODE.fullmatch(operation):
        raise ActionAuditError("Invalid action operation.")
    if source not in _ALLOWED_SOURCES or status not in _ALLOWED_STATUSES:
        raise ActionAuditError("Invalid action source or status.")
    if confirmation_state not in _ALLOWED_CONFIRMATION:
        raise ActionAuditError("Invalid action confirmation state.")
    if verification_status not in _ALLOWED_VERIFICATION:
        raise ActionAuditError("Invalid action verification status.")
    if actor_user_id is not None and (type(actor_user_id) is not int or actor_user_id < 1):
        raise ActionAuditError("Invalid action owner.")
    if discord_user_id is not None and not re.fullmatch(r"[0-9]{1,24}", discord_user_id):
        raise ActionAuditError("Invalid Discord user identifier.")
    if server_identifier is not None and not _SAFE_IDENTIFIER.fullmatch(server_identifier):
        raise ActionAuditError("Invalid server identifier.")
    if action_ref is None:
        action_ref = "ORI-ACT-" + datetime.now(UTC).strftime("%Y%m%d") + "-" + secrets.token_hex(8).upper()
    if not re.fullmatch(r"ORI-ACT-[0-9]{8}-[A-F0-9]{16}", action_ref):
        raise ActionAuditError("Invalid action reference.")
    if approval_id is not None and not re.fullmatch(r"[a-f0-9]{32}", approval_id):
        raise ActionAuditError("Invalid action approval reference.")
    if error_code is not None and not _SAFE_CODE.fullmatch(error_code):
        raise ActionAuditError("Invalid action error code.")

    now = datetime.now(UTC).isoformat()
    summary = _clean_summary(result_summary)
    database_path = database_path or get_database_path()
    with _database(database_path) as connection:
        cursor = connection.execute(
            """
            INSERT INTO action_audit_events (
                action_ref, approval_id, actor_user_id, discord_user_id, server_identifier,
                operation, source, status, confirmation_state, result_summary,
                error_code, verification_status, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                action_ref, approval_id, actor_user_id, discord_user_id, server_identifier,
                operation, source, status, confirmation_state, summary,
                error_code, verification_status, now,
            ),
        )
        event_id = int(cursor.lastrowid)

    event = {
        "event_id": event_id,
        "action_ref": action_ref,
        "approval_id": approval_id,
        "actor_user_id": actor_user_id,
        "discord_user_id": discord_user_id,
        "server_identifier": server_identifier,
        "operation": operation,
        "source": source,
        "status": status,
        "confirmation_state": confirmation_state,
        "result_summary": summary,
        "error_code": error_code,
        "verification_status": verification_status,
        "created_at": now,
    }
    try:
        _write_jsonl_mirror(event)
    except OSError:
        # SQLite remains authoritative; the caller can inspect mirror health
        # through logs without losing the committed action record.
        import logging
        logging.getLogger("orinoco.actions.audit").exception(
            "Action audit JSONL mirror write failed (event_id=%s).", event_id
        )
    return event


def list_action_events(
    *,
    limit: int = 100,
    offset: int = 0,
    status: str | None = None,
    actor_user_id: int | None = None,
    server_identifier: str | None = None,
    operation: str | None = None,
    source: str | None = None,
    created_from: str | None = None,
    created_to: str | None = None,
    database_path: Path | None = None,
) -> list[dict[str, Any]]:
    """Return newest audit events with bounded, allowlisted filters."""
    if type(limit) is not int or not 1 <= limit <= 500:
        raise ActionAuditError("Action history limit must be between 1 and 500.")
    if type(offset) is not int or not 0 <= offset <= 1000000:
        raise ActionAuditError("Invalid action history offset.")
    if status is not None and status not in _ALLOWED_STATUSES:
        raise ActionAuditError("Invalid action history status filter.")
    if actor_user_id is not None and (type(actor_user_id) is not int or actor_user_id < 1):
        raise ActionAuditError("Invalid action history owner filter.")
    if server_identifier is not None and not _SAFE_IDENTIFIER.fullmatch(server_identifier):
        raise ActionAuditError("Invalid action history server filter.")
    if operation is not None and not _SAFE_CODE.fullmatch(operation):
        raise ActionAuditError("Invalid action history operation filter.")
    if source is not None and source not in _ALLOWED_SOURCES:
        raise ActionAuditError("Invalid action history source filter.")
    if (
        (created_from is not None and (
            not isinstance(created_from, str)
            or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", created_from)
        ))
        or (created_to is not None and (
            not isinstance(created_to, str)
            or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", created_to)
        ))
    ):
        raise ActionAuditError("Action history dates must use YYYY-MM-DD.")
    try:
        start_date = date.fromisoformat(created_from) if created_from is not None else None
        end_date = date.fromisoformat(created_to) if created_to is not None else None
    except ValueError as exc:
        raise ActionAuditError("Action history dates must use YYYY-MM-DD.") from exc
    if start_date is not None and end_date is not None and start_date > end_date:
        raise ActionAuditError("Action history start date must not be after its end date.")
    if end_date == date.max:
        raise ActionAuditError("Action history end date is out of range.")
    clauses: list[str] = []
    parameters: list[object] = []
    if status is not None:
        clauses.append("status = ?")
        parameters.append(status)
    if actor_user_id is not None:
        clauses.append("e.actor_user_id = ?")
        parameters.append(actor_user_id)
    if server_identifier is not None:
        clauses.append("e.server_identifier = ?")
        parameters.append(server_identifier)
    if operation is not None:
        clauses.append("e.operation = ?")
        parameters.append(operation)
    if source is not None:
        clauses.append("e.source = ?")
        parameters.append(source)
    if start_date is not None:
        clauses.append("e.created_at >= ?")
        parameters.append(datetime.combine(start_date, time.min, tzinfo=UTC).isoformat())
    if end_date is not None:
        clauses.append("e.created_at < ?")
        parameters.append(datetime.combine(end_date + timedelta(days=1), time.min, tzinfo=UTC).isoformat())
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    parameters.extend((limit, offset))
    with _database(database_path or get_database_path()) as connection:
        rows = connection.execute(
            "SELECT e.*, u.username AS actor_username FROM action_audit_events e "
            "LEFT JOIN users u ON u.id = e.actor_user_id" + where
            + " ORDER BY e.id DESC LIMIT ? OFFSET ?",
            parameters,
        ).fetchall()
    return [dict(row) for row in rows]


def read_action_log() -> str:
    """Read the bounded, rotated JSONL mirror for an administrator download."""
    current = _log_path()
    paths = [current.with_name(current.name + f".{index}") for index in range(_LOG_BACKUPS, 0, -1)]
    paths.append(current)
    chunks: list[str] = []
    total = 0
    for path in paths:
        if not path.exists():
            continue
        if path.is_symlink():
            raise OSError("Action log contains an unsafe symbolic link.")
        flags = os.O_RDONLY
        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW
        descriptor = os.open(path, flags)
        try:
            metadata = os.fstat(descriptor)
            if not stat.S_ISREG(metadata.st_mode) or metadata.st_size > _LOG_MAX_BYTES:
                raise OSError("Action log file is not a bounded regular file.")
            total += metadata.st_size
            if total > _LOG_MAX_BYTES * (_LOG_BACKUPS + 1):
                raise OSError("Action log download exceeds its size limit.")
            data = bytearray()
            while True:
                chunk = os.read(descriptor, min(65536, _LOG_MAX_BYTES + 1 - len(data)))
                if not chunk:
                    break
                data.extend(chunk)
                if len(data) > _LOG_MAX_BYTES:
                    raise OSError("Action log file exceeds its size limit.")
            chunks.append(bytes(data).decode("utf-8", errors="strict"))
        finally:
            os.close(descriptor)
    return "".join(chunks)
