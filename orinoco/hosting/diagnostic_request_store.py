"""Transactional persistence for incident-bound diagnostic requests.

Request records are not consent grants. A delivered request remains inactive
until the verified customer explicitly approves the exact request.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from orinoco.db import DEFAULT_DATABASE_PATH, _database
from orinoco.hosting.diagnostic_requests import (
    DiagnosticRequest,
    DiagnosticRequestState,
    RequestDecision,
    evaluate_request_creation,
    transition_request,
)


def _from_row(row: sqlite3.Row) -> DiagnosticRequest:
    return DiagnosticRequest(
        request_id=str(row["request_id"]),
        incident_key=str(row["incident_key"]),
        tenant_id=int(row["tenant_user_id"]),
        server_identifier=str(row["server_identifier"]),
        reason=str(row["reason"]),
        categories=frozenset(json.loads(str(row["categories_json"]))),
        created_at=datetime.fromisoformat(str(row["created_at"])),
        expires_at=datetime.fromisoformat(str(row["expires_at"])),
        state=DiagnosticRequestState(str(row["state"])),
    )


def create_diagnostic_request(
    request: DiagnosticRequest,
    *,
    now: datetime | None = None,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> RequestDecision:
    """Create one request per incident with a transactional seven-day cooldown."""
    now = now or datetime.now(UTC)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("Request decision time must include a timezone.")
    if request.state is not DiagnosticRequestState.PENDING_DELIVERY:
        raise ValueError("New diagnostic requests must start pending delivery.")
    with _database(database_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        existing = connection.execute(
            """
            SELECT incident_key FROM hosting_diagnostic_requests
            WHERE tenant_user_id = ? AND server_identifier = ?
            """,
            (request.tenant_id, request.server_identifier),
        ).fetchall()
        latest = connection.execute(
            """
            SELECT created_at FROM hosting_diagnostic_requests
            WHERE tenant_user_id = ? AND server_identifier = ?
            ORDER BY created_at DESC LIMIT 1
            """,
            (request.tenant_id, request.server_identifier),
        ).fetchone()
        last_request_at = (
            datetime.fromisoformat(str(latest["created_at"])) if latest else None
        )
        decision = evaluate_request_creation(
            tenant_id=request.tenant_id,
            server_identifier=request.server_identifier,
            incident_key=request.incident_key,
            now=now,
            last_request_at=last_request_at,
            existing_incident_keys=(str(row["incident_key"]) for row in existing),
        )
        if not decision.allowed:
            return decision
        try:
            connection.execute(
                """
                INSERT INTO hosting_diagnostic_requests (
                    request_id, incident_key, tenant_user_id, server_identifier,
                    reason, categories_json, state, created_at, expires_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    request.request_id,
                    request.incident_key,
                    request.tenant_id,
                    request.server_identifier,
                    request.reason,
                    json.dumps(sorted(request.categories), separators=(",", ":")),
                    request.state.value,
                    request.created_at.astimezone(UTC).isoformat(),
                    request.expires_at.astimezone(UTC).isoformat(),
                ),
            )
        except sqlite3.IntegrityError:
            # Unique incident key and request ID constraints are a final
            # concurrency guard, not a reason to retry or broaden the scope.
            return RequestDecision(False, "incident_already_requested")
        return decision


def get_diagnostic_request(
    request_id: str,
    *,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> DiagnosticRequest | None:
    """Return one request by its unguessable reference, without granting consent."""
    with _database(database_path) as connection:
        row = connection.execute(
            "SELECT * FROM hosting_diagnostic_requests WHERE request_id = ?",
            (request_id,),
        ).fetchone()
    return _from_row(row) if row is not None else None


def transition_diagnostic_request(
    request_id: str,
    next_state: DiagnosticRequestState,
    *,
    now: datetime | None = None,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> DiagnosticRequest:
    """Apply a single allowed state transition under a write lock."""
    now = now or datetime.now(UTC)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("Transition time must include a timezone.")
    with _database(database_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            "SELECT * FROM hosting_diagnostic_requests WHERE request_id = ?",
            (request_id,),
        ).fetchone()
        if row is None:
            raise ValueError("Diagnostic request was not found.")
        current = _from_row(row)
        updated = transition_request(current, next_state)
        delivered_at = now.astimezone(UTC).isoformat() if next_state is DiagnosticRequestState.DELIVERED else row["delivered_at"]
        responded_at = (
            now.astimezone(UTC).isoformat()
            if next_state in {
                DiagnosticRequestState.APPROVED,
                DiagnosticRequestState.DECLINED,
                DiagnosticRequestState.STAFF_HELP_REQUESTED,
            }
            else row["responded_at"]
        )
        cursor = connection.execute(
            """
            UPDATE hosting_diagnostic_requests
            SET state = ?, delivered_at = ?, responded_at = ?
            WHERE request_id = ? AND state = ?
            """,
            (updated.state.value, delivered_at, responded_at, request_id, current.state.value),
        )
        if cursor.rowcount != 1:
            raise ValueError("Diagnostic request changed concurrently; reload it.")
        return updated
