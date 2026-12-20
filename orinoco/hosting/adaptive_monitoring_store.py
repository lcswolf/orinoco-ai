"""Durable, identity-checked storage for enhanced diagnostic approvals.

The caller must still re-check the returned approval immediately before each
collection. This module never starts a collector or changes a game server.
"""
from __future__ import annotations

import json
import secrets
from datetime import UTC, datetime, timedelta
from pathlib import Path

from orinoco.db import DEFAULT_DATABASE_PATH, _database
from orinoco.hosting.adaptive_monitoring import (
    ApprovalActor,
    DiagnosticApproval,
    create_diagnostic_approval,
)


def create_persisted_diagnostic_approval(
    *,
    tenant_id: int,
    approver_user_id: int,
    actor: ApprovalActor,
    server_identifier: str,
    reason: str,
    categories: set[str] | frozenset[str],
    duration: timedelta,
    customer_consent_required: bool = True,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> DiagnosticApproval:
    """Create an approval only after verifying the actor against the users table."""
    if isinstance(tenant_id, bool) or not isinstance(tenant_id, int) or tenant_id <= 0:
        raise ValueError("Approval tenant is invalid.")
    if isinstance(approver_user_id, bool) or not isinstance(approver_user_id, int) or approver_user_id <= 0:
        raise ValueError("Approver identity is invalid.")
    if not isinstance(actor, ApprovalActor):
        raise ValueError("Approval actor type is invalid.")

    now = datetime.now(UTC)
    approval_id = secrets.token_urlsafe(24)
    with _database(database_path) as connection:
        tenant = connection.execute(
            "SELECT active FROM users WHERE id = ?", (tenant_id,)
        ).fetchone()
        approver = connection.execute(
            "SELECT active, role FROM users WHERE id = ?", (approver_user_id,)
        ).fetchone()
        if tenant is None or not bool(tenant["active"]):
            raise PermissionError("The customer account is unavailable.")
        if approver is None or not bool(approver["active"]):
            raise PermissionError("The approving account is unavailable.")
        if actor is ApprovalActor.OWNER and approver_user_id != tenant_id:
            raise PermissionError("Only the customer account owner can grant owner approval.")
        if actor is ApprovalActor.STAFF and str(approver["role"]) != "admin":
            raise PermissionError("An active administrator account is required for staff approval.")

        approval = create_diagnostic_approval(
            tenant_id=tenant_id,
            server_identifier=server_identifier,
            actor=actor,
            approver_id=f"user:{approver_user_id}",
            reason=reason,
            categories=categories,
            approved_at=now,
            duration=duration,
            approval_id=approval_id,
            customer_consent_required=customer_consent_required,
        )
        connection.execute(
            """
            INSERT INTO hosting_diagnostic_approvals
                (approval_id, tenant_user_id, server_identifier, actor_type,
                 approver_user_id, reason, categories_json, approved_at,
                 expires_at, revoked_at, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?)
            """,
            (
                approval.approval_id, tenant_id, server_identifier, actor.value,
                approver_user_id, reason, json.dumps(sorted(approval.categories)),
                approval.approved_at.isoformat(), approval.expires_at.isoformat(),
                now.isoformat(),
            ),
        )
    return approval


def get_active_diagnostic_approval(
    *,
    tenant_id: int,
    server_identifier: str,
    now: datetime | None = None,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> DiagnosticApproval | None:
    """Return the newest currently active approval for an exact tenant/server pair."""
    current = now or datetime.now(UTC)
    if current.tzinfo is None or current.utcoffset() is None:
        raise ValueError("Approval lookup time must include a timezone.")
    with _database(database_path) as connection:
        row = connection.execute(
            """
            SELECT a.approval_id, a.tenant_user_id, a.server_identifier, a.actor_type,
                   a.approver_user_id, a.reason, a.categories_json, a.approved_at, a.expires_at
            FROM hosting_diagnostic_approvals a
            JOIN users tenant ON tenant.id = a.tenant_user_id AND tenant.active = 1
            JOIN users approver ON approver.id = a.approver_user_id AND approver.active = 1
            WHERE a.tenant_user_id = ? AND a.server_identifier = ?
              AND a.revoked_at IS NULL AND a.approved_at <= ? AND a.expires_at > ?
              AND (
                  (a.actor_type = 'owner' AND a.approver_user_id = a.tenant_user_id)
                  OR (a.actor_type = 'staff' AND approver.role = 'admin')
              )
            ORDER BY a.approved_at DESC LIMIT 1
            """,
            (tenant_id, server_identifier, current.isoformat(), current.isoformat()),
        ).fetchone()
    if row is None:
        return None
    try:
        categories = frozenset(json.loads(str(row["categories_json"])))
        actor = ApprovalActor(str(row["actor_type"]))
        approved_at = datetime.fromisoformat(str(row["approved_at"]))
        expires_at = datetime.fromisoformat(str(row["expires_at"]))
    except (TypeError, ValueError, json.JSONDecodeError):
        # Corrupt approval data must never authorise collection.
        return None
    try:
        return DiagnosticApproval(
            tenant_id=int(row["tenant_user_id"]),
            server_identifier=str(row["server_identifier"]),
            actor=actor,
            approver_id=f"user:{int(row['approver_user_id'])}",
            reason=str(row["reason"]),
            categories=categories,
            approved_at=approved_at,
            expires_at=expires_at,
            approval_id=str(row["approval_id"]),
        )
    except (TypeError, ValueError):
        return None


def revoke_diagnostic_approval(
    *,
    approval_id: str,
    requester_user_id: int,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> bool:
    """Revoke an approval by its owner or an active administrator, idempotently."""
    if not isinstance(approval_id, str) or not 16 <= len(approval_id) <= 128:
        raise ValueError("Approval reference is invalid.")
    if isinstance(requester_user_id, bool) or not isinstance(requester_user_id, int) or requester_user_id <= 0:
        raise ValueError("Requester identity is invalid.")
    now = datetime.now(UTC).isoformat()
    with _database(database_path) as connection:
        row = connection.execute(
            """
            SELECT a.tenant_user_id, u.role, u.active
            FROM hosting_diagnostic_approvals a
            JOIN users u ON u.id = ?
            WHERE a.approval_id = ?
            """,
            (requester_user_id, approval_id),
        ).fetchone()
        if row is None or not bool(row["active"]):
            return False
        if requester_user_id != int(row["tenant_user_id"]) and str(row["role"]) != "admin":
            raise PermissionError("Only the customer owner or an administrator can revoke this approval.")
        cursor = connection.execute(
            """
            UPDATE hosting_diagnostic_approvals SET revoked_at = ?
            WHERE approval_id = ? AND revoked_at IS NULL
            """,
            (now, approval_id),
        )
        return cursor.rowcount == 1
