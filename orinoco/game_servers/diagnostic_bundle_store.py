"""Tenant-scoped persistence for bounded diagnostic evidence envelopes.

This store persists only the allowlisted schema-v1 envelope. It does not
collect evidence or grant authority to retrieve referenced evidence objects.
Callers must still enforce customer consent and server ownership before save
and must authenticate the tenant before read/list operations.
"""
from __future__ import annotations

import json
import secrets
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

from orinoco.db import DEFAULT_DATABASE_PATH, _database
from orinoco.game_servers.diagnostic_bundle import DiagnosticBundle, DiagnosticEvidence

RETENTION = timedelta(days=7)
MAX_PAYLOAD_BYTES = 64 * 1024
MAX_LIST_LIMIT = 100


def _aware(value: datetime, field: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must include a timezone.")
    return value.astimezone(UTC)


def _tenant_active(connection, tenant_id: int) -> bool:
    row = connection.execute(
        "SELECT 1 FROM users WHERE id = ? AND active = 1", (tenant_id,)
    ).fetchone()
    return row is not None


def _decode(payload: str) -> DiagnosticBundle:
    try:
        data = json.loads(payload)
        if not isinstance(data, dict) or set(data) != {
            "schema_version", "correlation_id", "tenant_id", "server_identifier",
            "node_reference", "window_start", "window_end", "created_at", "evidence",
        }:
            raise ValueError
        if not isinstance(data["evidence"], list):
            raise ValueError
        evidence = tuple(
            DiagnosticEvidence(
                source=item["source"],
                outcome=item["outcome"],
                observed_at=datetime.fromisoformat(item["observed_at"]),
                confidence=item["confidence"],
                completeness=item["completeness"],
                summary_code=item["summary_code"],
                evidence_ref=item["evidence_ref"],
                age_seconds=item["age_seconds"],
                collection_duration_ms=item["collection_duration_ms"],
                truncated=item["truncated"],
            )
            for item in data["evidence"]
            if isinstance(item, dict)
        )
        if len(evidence) != len(data["evidence"]):
            raise ValueError
        return DiagnosticBundle(
            schema_version=data["schema_version"],
            correlation_id=data["correlation_id"],
            tenant_id=data["tenant_id"],
            server_identifier=data["server_identifier"],
            node_reference=data["node_reference"],
            window_start=datetime.fromisoformat(data["window_start"]),
            window_end=datetime.fromisoformat(data["window_end"]),
            created_at=datetime.fromisoformat(data["created_at"]),
            evidence=evidence,
        )
    except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        raise ValueError("Stored diagnostic evidence is invalid; refusing to return it.") from exc


def save_diagnostic_bundle(
    bundle: DiagnosticBundle,
    *,
    now: datetime | None = None,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> str:
    """Persist one envelope for an active tenant and return its opaque bundle ID."""
    if not isinstance(bundle, DiagnosticBundle):
        raise TypeError("A validated diagnostic bundle is required.")
    current = _aware(now or datetime.now(UTC), "Storage time")
    payload = json.dumps(
        bundle.to_safe_dict(), ensure_ascii=True, sort_keys=True, separators=(",", ":")
    )
    if len(payload.encode("utf-8")) > MAX_PAYLOAD_BYTES:
        raise ValueError("Diagnostic evidence exceeds the storage size limit.")
    bundle_id = secrets.token_urlsafe(24)
    expires_at = current + RETENTION
    with _database(database_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        if not _tenant_active(connection, bundle.tenant_id):
            raise PermissionError("The diagnostic tenant account is unavailable.")
        try:
            connection.execute(
                """
                INSERT INTO diagnostic_evidence_bundles
                    (bundle_id, tenant_user_id, server_identifier, correlation_id,
                     schema_version, created_at, expires_at, payload_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    bundle_id, bundle.tenant_id, bundle.server_identifier,
                    bundle.correlation_id, bundle.schema_version,
                    current.isoformat(), expires_at.isoformat(), payload,
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise ValueError("A diagnostic bundle already exists for this incident scope.") from exc
    return bundle_id


def get_diagnostic_bundle(
    bundle_id: str,
    *,
    tenant_id: int,
    now: datetime | None = None,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> DiagnosticBundle | None:
    """Return a bundle only to its exact active tenant, before retention expiry."""
    if not isinstance(bundle_id, str) or not 16 <= len(bundle_id) <= 64:
        return None
    if isinstance(tenant_id, bool) or not isinstance(tenant_id, int) or tenant_id <= 0:
        raise ValueError("Diagnostic tenant identity is invalid.")
    current = _aware(now or datetime.now(UTC), "Lookup time")
    with _database(database_path) as connection:
        if not _tenant_active(connection, tenant_id):
            return None
        row = connection.execute(
            """
            SELECT payload_json FROM diagnostic_evidence_bundles
            WHERE bundle_id = ? AND tenant_user_id = ? AND expires_at > ?
            """,
            (bundle_id, tenant_id, current.isoformat()),
        ).fetchone()
    if row is None:
        return None
    bundle = _decode(str(row["payload_json"]))
    if bundle.tenant_id != tenant_id:
        raise ValueError("Stored diagnostic tenant scope is inconsistent.")
    return bundle


def list_diagnostic_bundles(
    *,
    tenant_id: int,
    server_identifier: str,
    limit: int = 20,
    now: datetime | None = None,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> list[DiagnosticBundle]:
    """List recent unexpired bundles for one exact tenant/server scope."""
    if isinstance(tenant_id, bool) or not isinstance(tenant_id, int) or tenant_id <= 0:
        raise ValueError("Diagnostic tenant identity is invalid.")
    if not isinstance(server_identifier, str) or not 1 <= len(server_identifier) <= 64:
        raise ValueError("Diagnostic server identity is invalid.")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= MAX_LIST_LIMIT:
        raise ValueError("Diagnostic bundle limit must be between 1 and 100.")
    current = _aware(now or datetime.now(UTC), "Lookup time")
    with _database(database_path) as connection:
        if not _tenant_active(connection, tenant_id):
            return []
        rows = connection.execute(
            """
            SELECT payload_json FROM diagnostic_evidence_bundles
            WHERE tenant_user_id = ? AND server_identifier = ? AND expires_at > ?
            ORDER BY created_at DESC, bundle_id
            LIMIT ?
            """,
            (tenant_id, server_identifier, current.isoformat(), limit),
        ).fetchall()
    bundles = [_decode(str(row["payload_json"])) for row in rows]
    if any(bundle.tenant_id != tenant_id or bundle.server_identifier != server_identifier for bundle in bundles):
        raise ValueError("Stored diagnostic scope is inconsistent.")
    return bundles


def prune_expired_diagnostic_bundles(
    *,
    now: datetime | None = None,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> int:
    """Delete expired compact envelopes; referenced evidence is never followed."""
    current = _aware(now or datetime.now(UTC), "Prune time")
    with _database(database_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        cursor = connection.execute(
            "DELETE FROM diagnostic_evidence_bundles WHERE expires_at <= ?",
            (current.isoformat(),),
        )
        return int(cursor.rowcount)
