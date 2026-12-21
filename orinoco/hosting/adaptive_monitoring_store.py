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
    expected_panel_origin: str | None = None,
    expected_encrypted_token: str | None = None,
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
    if actor is ApprovalActor.OWNER and (
        not isinstance(expected_panel_origin, str)
        or not expected_panel_origin.startswith("https://")
        or not isinstance(expected_encrypted_token, str)
        or not expected_encrypted_token
    ):
        raise ValueError("A verified active Panel credential is required for owner consent.")

    now = datetime.now(UTC)
    approval_id = secrets.token_urlsafe(24)
    with _database(database_path) as connection:
        # Acquire the write lock before reading the active credential so an
        # account switch cannot race between credential verification and insert.
        connection.execute("BEGIN IMMEDIATE")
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
        if actor is ApprovalActor.OWNER:
            active_credential = connection.execute(
                "SELECT panel_origin, encrypted_token FROM hosting_client_credentials WHERE user_id = ?",
                (tenant_id,),
            ).fetchone()
            if (
                active_credential is None
                or str(active_credential["panel_origin"]) != expected_panel_origin
                or str(active_credential["encrypted_token"]) != expected_encrypted_token
            ):
                raise PermissionError(
                    "The active Game Panel credential changed. Verify the account again before approving."
                )
        if actor is ApprovalActor.STAFF and str(approver["role"]) != "admin":
            raise PermissionError("An active administrator account is required for staff approval.")

        if actor is ApprovalActor.STAFF:
            if not customer_consent_required:
                raise PermissionError("Staff authorisation cannot waive customer consent.")
            owner_row = connection.execute(
                """
                SELECT categories_json, expires_at
                FROM hosting_diagnostic_approvals
                WHERE tenant_user_id = ? AND server_identifier = ?
                  AND actor_type = 'owner' AND revoked_at IS NULL
                  AND approved_at <= ? AND expires_at > ?
                ORDER BY approved_at DESC LIMIT 1
                """,
                (tenant_id, server_identifier, now.isoformat(), now.isoformat()),
            ).fetchone()
            if owner_row is None:
                raise PermissionError("Active customer owner consent is required before staff authorisation.")
            try:
                owner_categories = frozenset(json.loads(str(owner_row["categories_json"])))
                owner_expiry = datetime.fromisoformat(str(owner_row["expires_at"]))
            except (TypeError, ValueError, json.JSONDecodeError):
                raise PermissionError("Customer consent could not be verified safely.") from None
            if (
                not categories
                or not frozenset(categories) <= owner_categories
                or now + duration > owner_expiry
            ):
                raise PermissionError(
                    "Staff authorisation must stay within the customer's approved categories and expiry."
                )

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
        # Replacing consent must not leave an older approval able to
        # become active again if the newest approval is later revoked.
        revoke_actor_types = ("owner", "staff") if actor is ApprovalActor.OWNER else ("staff",)
        placeholders = ",".join("?" for _ in revoke_actor_types)
        connection.execute(
            f"""
            UPDATE hosting_diagnostic_approvals
            SET revoked_at = ?
            WHERE tenant_user_id = ? AND server_identifier = ?
              AND actor_type IN ({placeholders})
              AND revoked_at IS NULL AND expires_at > ?
            """,
            (now.isoformat(), tenant_id, server_identifier, *revoke_actor_types, now.isoformat()),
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
              AND a.actor_type = 'owner' AND a.approver_user_id = a.tenant_user_id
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


def get_active_staff_diagnostic_authorization(
    *,
    tenant_id: int,
    server_identifier: str,
    now: datetime | None = None,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> DiagnosticApproval | None:
    """Return staff scope only when matching customer consent is still active."""
    current = now or datetime.now(UTC)
    if current.tzinfo is None or current.utcoffset() is None:
        raise ValueError("Authorization lookup time must include a timezone.")
    with _database(database_path) as connection:
        row = connection.execute(
            """
            SELECT staff.approval_id, staff.tenant_user_id, staff.server_identifier,
                   staff.actor_type, staff.approver_user_id, staff.reason,
                   staff.categories_json, staff.approved_at, staff.expires_at,
                   owner.categories_json AS owner_categories,
                   owner.expires_at AS owner_expires_at
            FROM hosting_diagnostic_approvals staff
            JOIN users tenant ON tenant.id = staff.tenant_user_id AND tenant.active = 1
            JOIN users approver ON approver.id = staff.approver_user_id
              AND approver.active = 1 AND approver.role = 'admin'
            JOIN hosting_diagnostic_approvals owner
              ON owner.tenant_user_id = staff.tenant_user_id
             AND owner.server_identifier = staff.server_identifier
             AND owner.actor_type = 'owner' AND owner.approver_user_id = owner.tenant_user_id
             AND owner.revoked_at IS NULL
             AND owner.approved_at <= ? AND owner.expires_at > ?
            WHERE staff.tenant_user_id = ? AND staff.server_identifier = ?
              AND staff.actor_type = 'staff' AND staff.revoked_at IS NULL
              AND staff.approved_at <= ? AND staff.expires_at > ?
              AND staff.expires_at <= owner.expires_at
            ORDER BY staff.approved_at DESC LIMIT 1
            """,
            (
                current.isoformat(), current.isoformat(), tenant_id, server_identifier,
                current.isoformat(), current.isoformat(),
            ),
        ).fetchone()
    if row is None:
        return None
    try:
        categories = frozenset(json.loads(str(row["categories_json"])))
        owner_categories = frozenset(json.loads(str(row["owner_categories"])))
        if not categories or not categories <= owner_categories:
            return None
        return DiagnosticApproval(
            tenant_id=int(row["tenant_user_id"]),
            server_identifier=str(row["server_identifier"]),
            actor=ApprovalActor.STAFF,
            approver_id=f"user:{int(row['approver_user_id'])}",
            reason=str(row["reason"]),
            categories=categories,
            approved_at=datetime.fromisoformat(str(row["approved_at"])),
            expires_at=datetime.fromisoformat(str(row["expires_at"])),
            approval_id=str(row["approval_id"]),
        )
    except (TypeError, ValueError, json.JSONDecodeError):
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
            SELECT a.tenant_user_id, a.server_identifier, a.actor_type,
                   u.role, u.active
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
        connection.execute("BEGIN IMMEDIATE")
        cursor = connection.execute(
            """
            UPDATE hosting_diagnostic_approvals SET revoked_at = ?
            WHERE approval_id = ? AND revoked_at IS NULL
            """,
            (now, approval_id),
        )
        if cursor.rowcount == 1 and str(row["actor_type"]) == "owner":
            connection.execute(
                """
                UPDATE hosting_diagnostic_approvals SET revoked_at = ?
                WHERE tenant_user_id = ? AND server_identifier = ?
                  AND actor_type = 'staff' AND revoked_at IS NULL
                """,
                (now, int(row["tenant_user_id"]), str(row["server_identifier"])),
            )
        return cursor.rowcount == 1



def list_diagnostic_approvals(
    *,
    tenant_id: int | None = None,
    limit: int = 100,
    include_inactive: bool = False,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> list[dict[str, object]]:
    """List minimal approval metadata for authorised customer/admin routes."""
    if tenant_id is not None and (
        isinstance(tenant_id, bool) or not isinstance(tenant_id, int) or tenant_id <= 0
    ):
        raise ValueError("Approval tenant is invalid.")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 200:
        raise ValueError("Approval list limit must be between 1 and 200.")
    where = [] if include_inactive else ["a.revoked_at IS NULL", "a.expires_at > ?"]
    params: list[object] = []
    if not include_inactive:
        params.append(datetime.now(UTC).isoformat())
    if tenant_id is not None:
        where.append("a.tenant_user_id = ?")
        params.append(tenant_id)
    query = """
        SELECT a.approval_id, a.tenant_user_id, a.server_identifier,
               a.actor_type, a.approver_user_id, a.reason, a.categories_json,
               a.approved_at, a.expires_at, a.revoked_at,
               tenant.username AS tenant_username, approver.username AS approver_username
        FROM hosting_diagnostic_approvals a
        JOIN users tenant ON tenant.id = a.tenant_user_id
        JOIN users approver ON approver.id = a.approver_user_id
    """
    if where:
        query += " WHERE " + " AND ".join(where)
    query += " ORDER BY a.created_at DESC LIMIT ?"
    params.append(limit)
    with _database(database_path) as connection:
        rows = connection.execute(query, params).fetchall()
    results: list[dict[str, object]] = []
    for row in rows:
        try:
            categories = sorted(frozenset(json.loads(str(row["categories_json"]))))
        except (TypeError, ValueError, json.JSONDecodeError):
            categories = []
        results.append({
            "approval_id": str(row["approval_id"]),
            "tenant_id": int(row["tenant_user_id"]),
            "tenant_username": str(row["tenant_username"]),
            "server_identifier": str(row["server_identifier"]),
            "actor_type": str(row["actor_type"]),
            "approver_user_id": int(row["approver_user_id"]),
            "approver_username": str(row["approver_username"]),
            "reason": str(row["reason"]),
            "categories": categories,
            "approved_at": str(row["approved_at"]),
            "expires_at": str(row["expires_at"]),
            "revoked_at": str(row["revoked_at"]) if row["revoked_at"] else None,
        })
    return results
