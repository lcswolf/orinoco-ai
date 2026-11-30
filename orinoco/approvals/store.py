"""Durable, owner-scoped approval lifecycle primitives.

This module records approvals but deliberately does not execute provider actions.
The caller must re-check live authorization immediately before execution.
"""
from __future__ import annotations

import json
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import Enum
from pathlib import Path
from typing import Any

from orinoco.db import DEFAULT_DATABASE_PATH, _database, initialise_database
from orinoco.approvals.policy import OperationClass, OperationIntent

_MIN_TTL_SECONDS = 30
_MAX_TTL_SECONDS = 24 * 60 * 60
_MAX_INTENT_BYTES = 64 * 1024


class ApprovalError(ValueError):
    """Raised for invalid approval lifecycle requests."""


class ApprovalStatus(str, Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    REVOKED = "revoked"
    EXPIRED = "expired"
    CONSUMED = "consumed"
    INVALIDATED = "invalidated"


@dataclass(frozen=True, slots=True)
class ApprovalRequest:
    approval_id: str
    owner_user_id: int
    intent_digest: str
    intent: dict[str, Any]
    status: ApprovalStatus
    created_at: str
    expires_at: str
    decided_at: str | None
    decided_by_user_id: int | None
    consumed_at: str | None


@dataclass(frozen=True, slots=True)
class ApprovalEvent:
    event_id: int
    approval_id: str
    actor_user_id: int | None
    event_type: str
    occurred_at: str
    reason: str | None = None


def _utc_now() -> datetime:
    """UTC clock isolated for deterministic lifecycle tests."""
    return datetime.now(UTC)


def _timestamp(value: datetime) -> str:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ApprovalError("Approval timestamps must be timezone-aware.")
    return value.astimezone(UTC).isoformat()


def _contains_sensitive_key(value: Any) -> bool:
    """Detect common secret-bearing fields before storing approval payloads."""
    sensitive_fragments = (
        "password", "passwd", "secret", "token", "apikey",
        "authorization", "credential",
    )
    if isinstance(value, dict):
        for key, nested in value.items():
            if not isinstance(key, str):
                return True
            normalized = "".join(character for character in key.lower() if character.isalnum())
            if any(fragment in normalized for fragment in sensitive_fragments):
                # Explicit references are identifiers, not secret material.
                if not normalized.endswith("ref"):
                    return True
            if _contains_sensitive_key(nested):
                return True
    elif isinstance(value, list):
        return any(_contains_sensitive_key(item) for item in value)
    return False


def _serialize_intent(intent: OperationIntent) -> tuple[str, str]:
    if intent.operation_class is OperationClass.READ_ONLY:
        raise ApprovalError("Read-only operations do not create approval requests.")
    payload = intent.canonical_payload()
    if _contains_sensitive_key(payload):
        raise ApprovalError(
            "Approval payloads cannot contain secret fields; use a secure secret reference."
        )
    try:
        digest = intent.canonical_digest()
        document = {
            "requester_id": intent.requester_id,
            "tenant_id": intent.tenant_id,
            "provider_id": intent.provider_id,
            "resource_id": intent.resource_id,
            "operation": intent.operation,
            "operation_class": intent.operation_class.value,
            "required_capability": intent.required_capability,
            "payload": intent.canonical_payload(),
            "policy_version": intent.policy_version,
        }
        encoded = json.dumps(
            document, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
            allow_nan=False,
        )
    except (TypeError, ValueError) as exc:
        raise ApprovalError("The operation intent is invalid.") from exc
    if len(encoded.encode("utf-8")) > _MAX_INTENT_BYTES:
        raise ApprovalError("The operation intent exceeds the approval storage limit.")
    return digest, encoded


def _request_from_row(row: sqlite3.Row) -> ApprovalRequest:
    try:
        intent = json.loads(str(row["intent_json"]))
        status = ApprovalStatus(str(row["status"]))
    except (TypeError, ValueError, json.JSONDecodeError) as exc:
        raise ApprovalError("Stored approval data is invalid.") from exc
    if not isinstance(intent, dict):
        raise ApprovalError("Stored approval intent is invalid.")
    return ApprovalRequest(
        approval_id=str(row["approval_id"]),
        owner_user_id=int(row["owner_user_id"]),
        intent_digest=str(row["intent_digest"]),
        intent=intent,
        status=status,
        created_at=str(row["created_at"]),
        expires_at=str(row["expires_at"]),
        decided_at=str(row["decided_at"]) if row["decided_at"] is not None else None,
        decided_by_user_id=(
            int(row["decided_by_user_id"])
            if row["decided_by_user_id"] is not None else None
        ),
        consumed_at=str(row["consumed_at"]) if row["consumed_at"] is not None else None,
    )


def _audit(
    connection: sqlite3.Connection,
    approval_id: str,
    actor_user_id: int | None,
    event_type: str,
    occurred_at: str,
    reason: str | None = None,
) -> None:
    connection.execute(
        """
        INSERT INTO approval_events
            (approval_id, actor_user_id, event_type, occurred_at, reason)
        VALUES (?, ?, ?, ?, ?)
        """,
        (approval_id, actor_user_id, event_type, occurred_at, reason),
    )


def _expire_locked(connection: sqlite3.Connection, approval_id: str, now: str) -> bool:
    cursor = connection.execute(
        """
        UPDATE approval_requests SET status = 'expired'
        WHERE approval_id = ? AND status IN ('pending', 'approved') AND expires_at <= ?
        """,
        (approval_id, now),
    )
    if cursor.rowcount:
        _audit(connection, approval_id, None, "expired", now)
    return cursor.rowcount == 1


def create_approval_request(
    owner_user_id: int,
    intent: OperationIntent,
    *,
    expires_in_seconds: int = 300,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> ApprovalRequest:
    """Create a pending request for a state-changing intent."""
    if (
        not isinstance(owner_user_id, int)
        or isinstance(owner_user_id, bool)
        or owner_user_id < 1
    ):
        raise ApprovalError("The approval owner account is invalid.")
    if (
        not isinstance(expires_in_seconds, int)
        or isinstance(expires_in_seconds, bool)
        or not (_MIN_TTL_SECONDS <= expires_in_seconds <= _MAX_TTL_SECONDS)
    ):
        raise ApprovalError("Approval expiry must be between 30 seconds and 24 hours.")
    # The authenticated account is the approval owner. Do not allow a caller
    # to store an intent attributed to a different requester and rely on a
    # later route to notice the mismatch.
    if not isinstance(intent, OperationIntent) or intent.requester_id != str(owner_user_id):
        raise ApprovalError("The operation requester must match the approval owner.")
    digest, intent_json = _serialize_intent(intent)
    now_dt = _utc_now()
    created_at = _timestamp(now_dt)
    expires_at = _timestamp(now_dt + timedelta(seconds=expires_in_seconds))
    approval_id = uuid.uuid4().hex
    initialise_database(database_path)
    with _database(database_path) as connection:
        account = connection.execute(
            "SELECT active FROM users WHERE id = ?", (owner_user_id,)
        ).fetchone()
        if account is None or not bool(account["active"]):
            raise ApprovalError("The approval owner account is unavailable.")
        connection.execute(
            """
            INSERT INTO approval_requests
                (approval_id, owner_user_id, intent_digest, intent_json, status,
                 created_at, expires_at)
            VALUES (?, ?, ?, ?, 'pending', ?, ?)
            """,
            (approval_id, owner_user_id, digest, intent_json, created_at, expires_at),
        )
        _audit(connection, approval_id, owner_user_id, "requested", created_at)
        row = connection.execute(
            "SELECT * FROM approval_requests WHERE approval_id = ?", (approval_id,)
        ).fetchone()
    return _request_from_row(row)


def get_approval_request(
    approval_id: str,
    owner_user_id: int,
    *,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> ApprovalRequest | None:
    """Read an approval only inside its owning account; expire it as needed."""
    now = _timestamp(_utc_now())
    with _database(database_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            "SELECT * FROM approval_requests WHERE approval_id = ? AND owner_user_id = ?",
            (approval_id, owner_user_id),
        ).fetchone()
        if row is None:
            return None
        _expire_locked(connection, approval_id, now)
        row = connection.execute(
            "SELECT * FROM approval_requests WHERE approval_id = ? AND owner_user_id = ?",
            (approval_id, owner_user_id),
        ).fetchone()
    return _request_from_row(row)


def decide_approval_request(
    approval_id: str,
    owner_user_id: int,
    *,
    approve: bool,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> ApprovalRequest:
    """Approve or reject a pending request once, by its owning account."""
    if not isinstance(approve, bool):
        raise ApprovalError("Approval decision must be explicit.")
    now = _timestamp(_utc_now())
    new_status = ApprovalStatus.APPROVED if approve else ApprovalStatus.REJECTED
    event = new_status.value
    expired = False
    with _database(database_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            "SELECT * FROM approval_requests WHERE approval_id = ? AND owner_user_id = ?",
            (approval_id, owner_user_id),
        ).fetchone()
        if row is None:
            raise ApprovalError("Approval request was not found.")
        # Commit expiry and its audit event before reporting the expired request.
        if _expire_locked(connection, approval_id, now):
            expired = True
        elif str(row["status"]) != ApprovalStatus.PENDING.value:
            raise ApprovalError("Approval request is no longer pending.")
        else:
            account = connection.execute(
                "SELECT active FROM users WHERE id = ?", (owner_user_id,)
            ).fetchone()
            if account is None or not bool(account["active"]):
                raise ApprovalError("The approval owner account is unavailable.")
            connection.execute(
                """
                UPDATE approval_requests
                SET status = ?, decided_at = ?, decided_by_user_id = ?
                WHERE approval_id = ? AND owner_user_id = ? AND status = 'pending'
                """,
                (new_status.value, now, owner_user_id, approval_id, owner_user_id),
            )
            _audit(connection, approval_id, owner_user_id, event, now)
            updated = connection.execute(
                "SELECT * FROM approval_requests WHERE approval_id = ?", (approval_id,)
            ).fetchone()
    if expired:
        raise ApprovalError("Approval request has expired.")
    return _request_from_row(updated)


def revoke_approval_request(
    approval_id: str,
    owner_user_id: int,
    *,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> bool:
    """Revoke a pending or approved request; consumed approvals cannot be revived."""
    now = _timestamp(_utc_now())
    with _database(database_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            "SELECT status FROM approval_requests WHERE approval_id = ? AND owner_user_id = ?",
            (approval_id, owner_user_id),
        ).fetchone()
        if row is None:
            return False
        _expire_locked(connection, approval_id, now)
        cursor = connection.execute(
            """
            UPDATE approval_requests SET status = 'revoked', decided_at = ?, decided_by_user_id = ?
            WHERE approval_id = ? AND owner_user_id = ? AND status IN ('pending', 'approved')
            """,
            (now, owner_user_id, approval_id, owner_user_id),
        )
        if cursor.rowcount:
            _audit(connection, approval_id, owner_user_id, "revoked", now)
    return cursor.rowcount == 1


def consume_approval_request(
    approval_id: str,
    owner_user_id: int,
    expected_intent_digest: str,
    *,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> bool:
    """Atomically consume one exact, unexpired approval; never execute provider work."""
    if not isinstance(expected_intent_digest, str) or len(expected_intent_digest) != 64:
        return False
    now = _timestamp(_utc_now())
    with _database(database_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            "SELECT status, intent_digest FROM approval_requests "
            "WHERE approval_id = ? AND owner_user_id = ?",
            (approval_id, owner_user_id),
        ).fetchone()
        if row is None:
            return False
        _expire_locked(connection, approval_id, now)
        if (
            str(row["status"]) != ApprovalStatus.APPROVED.value
            or str(row["intent_digest"]) != expected_intent_digest
        ):
            return False
        cursor = connection.execute(
            """
            UPDATE approval_requests SET status = 'consumed', consumed_at = ?
            WHERE approval_id = ? AND owner_user_id = ? AND status = 'approved'
              AND intent_digest = ? AND expires_at > ?
            """,
            (now, approval_id, owner_user_id, expected_intent_digest, now),
        )
        if cursor.rowcount:
            _audit(connection, approval_id, owner_user_id, "consumed", now)
    return cursor.rowcount == 1


def invalidate_approval_requests(
    owner_user_id: int,
    reason: str,
    *,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> int:
    """Invalidate all pending/approved requests for an account after a trust change.

    This deliberately invalidates broadly. Call it when policy, consent,
    credentials, ownership or provider permission changes; narrower invalidation
    can be added only when its scope is independently verified.
    """
    allowed_reasons = {
        "policy_changed",
        "identity_changed",
        "credential_revoked",
        "ownership_changed",
        "provider_permission_lost",
        "consent_revoked",
    }
    if reason not in allowed_reasons:
        raise ApprovalError("Approval invalidation reason is not recognized.")
    if (
        not isinstance(owner_user_id, int)
        or isinstance(owner_user_id, bool)
        or owner_user_id < 1
    ):
        raise ApprovalError("The approval owner account is invalid.")
    now = _timestamp(_utc_now())
    invalidated = 0
    with _database(database_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        rows = connection.execute(
            """
            SELECT approval_id FROM approval_requests
            WHERE owner_user_id = ? AND status IN ('pending', 'approved')
            """,
            (owner_user_id,),
        ).fetchall()
        for row in rows:
            approval_id = str(row["approval_id"])
            cursor = connection.execute(
                """
                UPDATE approval_requests
                SET status = 'invalidated', decided_at = ?, decided_by_user_id = NULL
                WHERE approval_id = ? AND owner_user_id = ?
                  AND status IN ('pending', 'approved')
                """,
                (now, approval_id, owner_user_id),
            )
            if cursor.rowcount:
                _audit(connection, approval_id, None, "invalidated", now, reason)
                invalidated += 1
    return invalidated


def list_approval_events(
    approval_id: str,
    owner_user_id: int,
    *,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> list[ApprovalEvent]:
    """Return a minimal lifecycle audit for the owning account only."""
    with _database(database_path) as connection:
        rows = connection.execute(
            """
            SELECT e.event_id, e.approval_id, e.actor_user_id, e.event_type, e.occurred_at, e.reason
            FROM approval_events e
            JOIN approval_requests a ON a.approval_id = e.approval_id
            WHERE e.approval_id = ? AND a.owner_user_id = ?
            ORDER BY e.event_id
            """,
            (approval_id, owner_user_id),
        ).fetchall()
    return [
        ApprovalEvent(
            event_id=int(row["event_id"]),
            approval_id=str(row["approval_id"]),
            actor_user_id=int(row["actor_user_id"]) if row["actor_user_id"] is not None else None,
            event_type=str(row["event_type"]),
            occurred_at=str(row["occurred_at"]),
            reason=str(row["reason"]) if row["reason"] is not None else None,
        )
        for row in rows
    ]
