"""Orinoco-side persistence for Host Worker inventory and enrolment.

This control-plane store is deliberately separate from the standalone worker
package. It stores only one-time token hashes and non-secret host metadata.
Certificate issuance, mTLS, CSR submission and heartbeat ingestion are not
implemented here and must not be inferred from a pending host record.
"""
from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import UTC, datetime
from pathlib import Path

from orinoco.db import DEFAULT_DATABASE_PATH, _database

_MIN_TOKEN_TTL_SECONDS = 60
_MAX_TOKEN_TTL_SECONDS = 600


class HostWorkerStoreError(RuntimeError):
    """Host Worker control-plane state could not be safely changed."""


def _positive_id(value: object, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"{field} must be a positive integer.")
    return value


def _timestamp() -> tuple[str, int]:
    now = datetime.now(UTC)
    return now.isoformat(), int(now.timestamp())


def _require_active_admin(connection, user_id: int) -> None:
    row = connection.execute(
        "SELECT id FROM users WHERE id=? AND role='admin' AND active=1",
        (user_id,),
    ).fetchone()
    if row is None:
        raise PermissionError("An active administrator is required.")


def _installation_id(connection) -> str:
    row = connection.execute(
        "SELECT installation_id FROM host_worker_installation WHERE singleton_id=1"
    ).fetchone()
    if row is not None:
        return str(row["installation_id"])
    value = str(uuid.uuid4())
    created_at, _ = _timestamp()
    connection.execute(
        "INSERT INTO host_worker_installation(singleton_id, installation_id, created_at) "
        "VALUES(1, ?, ?)",
        (value, created_at),
    )
    return value


def get_host_worker_installation_id(
    *, database_path: Path = DEFAULT_DATABASE_PATH
) -> str:
    """Return the stable, database-scoped Orinoco installation identifier."""
    with _database(database_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        return _installation_id(connection)


def create_host_record(
    *,
    owner_user_id: int,
    display_name: str,
    created_by_user_id: int,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> dict[str, object]:
    """Create a pending host record for an active customer account."""
    owner_id = _positive_id(owner_user_id, "owner_user_id")
    actor_id = _positive_id(created_by_user_id, "created_by_user_id")
    if not isinstance(display_name, str):
        raise ValueError("Host display name must be text.")
    label = display_name.strip()
    if not 1 <= len(label) <= 80 or any(ord(char) < 32 or ord(char) == 127 for char in label):
        raise ValueError("Host display name must contain 1–80 printable characters.")

    host_id = str(uuid.uuid4())
    created_at, _ = _timestamp()
    with _database(database_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        _require_active_admin(connection, actor_id)
        owner = connection.execute(
            "SELECT id FROM users WHERE id=? AND role='user' AND active=1",
            (owner_id,),
        ).fetchone()
        if owner is None:
            raise LookupError("Active customer account not found.")
        connection.execute(
            """
            INSERT INTO host_worker_hosts
                (host_id, owner_user_id, display_name, status, created_at, created_by_user_id)
            VALUES (?, ?, ?, 'pending_pairing', ?, ?)
            """,
            (host_id, owner_id, label, created_at, actor_id),
        )
        connection.execute(
            """
            INSERT INTO host_worker_events
                (host_id, actor_user_id, actor_type, event_type, occurred_at, reason_code)
            VALUES (?, ?, 'admin', 'host_created', ?, 'admin_created')
            """,
            (host_id, actor_id, created_at),
        )
    return {
        "host_id": host_id,
        "owner_user_id": owner_id,
        "display_name": label,
        "status": "pending_pairing",
        "created_at": created_at,
    }


def issue_host_worker_pairing_token(
    *,
    host_id: str,
    created_by_user_id: int,
    ttl_seconds: int = _MAX_TOKEN_TTL_SECONDS,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> dict[str, object]:
    """Issue a single-use token, returning its raw value once and storing only its hash."""
    actor_id = _positive_id(created_by_user_id, "created_by_user_id")
    if not isinstance(host_id, str):
        raise ValueError("Host identifier is invalid.")
    try:
        canonical_host_id = str(uuid.UUID(host_id))
    except (ValueError, AttributeError) as exc:
        raise ValueError("Host identifier is invalid.") from exc
    if isinstance(ttl_seconds, bool) or not isinstance(ttl_seconds, int):
        raise ValueError("Pairing token lifetime must be an integer.")
    if not _MIN_TOKEN_TTL_SECONDS <= ttl_seconds <= _MAX_TOKEN_TTL_SECONDS:
        raise ValueError("Pairing token lifetime must be between 60 and 600 seconds.")

    token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(token.encode("ascii")).hexdigest()
    created_at, now_epoch = _timestamp()
    expires_at = now_epoch + ttl_seconds
    with _database(database_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        _require_active_admin(connection, actor_id)
        host = connection.execute(
            "SELECT status FROM host_worker_hosts WHERE host_id=?",
            (canonical_host_id,),
        ).fetchone()
        if host is None:
            raise LookupError("Host record not found.")
        if host["status"] != "pending_pairing":
            raise HostWorkerStoreError("Pairing can only be started for a pending host record.")
        installation_id = _installation_id(connection)
        revoked = connection.execute(
            """
            UPDATE host_worker_enrolments
            SET revoked_at=?
            WHERE host_id=? AND consumed_at IS NULL AND revoked_at IS NULL
            """,
            (now_epoch, canonical_host_id),
        ).rowcount
        # Keep a bounded operational history of token verifiers; old tokens are
        # already unusable after expiry/revocation and are not audit records.
        connection.execute(
            """
            DELETE FROM host_worker_enrolments
            WHERE (expires_at < ? OR revoked_at < ? OR consumed_at < ?)
            AND host_id != ?
            """,
            (now_epoch - 30 * 86400, now_epoch - 30 * 86400,
             now_epoch - 30 * 86400, canonical_host_id),
        )
        connection.execute(
            """
            INSERT INTO host_worker_enrolments
                (token_hash, host_id, installation_id, expires_at, created_at, created_by_user_id)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (token_hash, canonical_host_id, installation_id, expires_at, created_at, actor_id),
        )
        connection.execute(
            """
            INSERT INTO host_worker_events
                (host_id, actor_user_id, actor_type, event_type, occurred_at, reason_code)
            VALUES (?, ?, 'admin', 'pairing_token_issued', ?, ?)
            """,
            (canonical_host_id, actor_id, created_at, "previous_token_revoked" if revoked else "new_token"),
        )
    return {
        "host_id": canonical_host_id,
        "installation_id": installation_id,
        "token": token,
        "expires_at": expires_at,
        "expires_at_utc": datetime.fromtimestamp(expires_at, UTC).isoformat(),
    }


def list_host_worker_records(
    *,
    requested_by_user_id: int,
    limit: int = 100,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> list[dict[str, object]]:
    """List bounded host metadata for active administrators; never return token material."""
    actor_id = _positive_id(requested_by_user_id, "requested_by_user_id")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 200:
        raise ValueError("Host list limit must be between 1 and 200.")
    with _database(database_path) as connection:
        _require_active_admin(connection, actor_id)
        rows = connection.execute(
            """
            SELECT host_id, owner_user_id, display_name, status, worker_id,
                   protocol_version, created_at, paired_at, verified_at, revoked_at,
                   last_heartbeat_received_at, last_heartbeat_observed_at,
                   last_heartbeat_sequence
            FROM host_worker_hosts
            ORDER BY created_at DESC, host_id
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return [dict(row) for row in rows]


def revoke_host_worker_record(
    *,
    host_id: str,
    revoked_by_user_id: int,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> bool:
    """Revoke a host and all outstanding enrolment tokens atomically."""
    actor_id = _positive_id(revoked_by_user_id, "revoked_by_user_id")
    if not isinstance(host_id, str):
        raise ValueError("Host identifier is invalid.")
    try:
        canonical_host_id = str(uuid.UUID(host_id))
    except (ValueError, AttributeError) as exc:
        raise ValueError("Host identifier is invalid.") from exc
    occurred_at, now_epoch = _timestamp()
    with _database(database_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        _require_active_admin(connection, actor_id)
        row = connection.execute(
            "SELECT status FROM host_worker_hosts WHERE host_id=?",
            (canonical_host_id,),
        ).fetchone()
        if row is None:
            raise LookupError("Host record not found.")
        if row["status"] == "revoked":
            return False
        connection.execute(
            """
            UPDATE host_worker_hosts
            SET status='revoked', revoked_at=?
            WHERE host_id=? AND status!='revoked'
            """,
            (occurred_at, canonical_host_id),
        )
        connection.execute(
            """
            UPDATE host_worker_enrolments
            SET revoked_at=?
            WHERE host_id=? AND consumed_at IS NULL AND revoked_at IS NULL
            """,
            (now_epoch, canonical_host_id),
        )
        connection.execute(
            """
            INSERT INTO host_worker_events
                (host_id, actor_user_id, actor_type, event_type, occurred_at, reason_code)
            VALUES (?, ?, 'admin', 'host_revoked', ?, 'admin_revoked')
            """,
            (canonical_host_id, actor_id, occurred_at),
        )
    return True
