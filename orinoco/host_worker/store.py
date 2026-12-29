"""Orinoco-side persistence for Host Worker inventory and enrolment.

This control-plane store is deliberately separate from the standalone worker
package. It stores one-time token hashes, non-secret host metadata and public
certificate metadata. It never stores worker private keys or CA private keys.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import secrets
import uuid
from datetime import UTC, datetime, timedelta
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
    is_disposable_test: bool = False,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> dict[str, object]:
    """Create a pending host record for an active customer account."""
    owner_id = _positive_id(owner_user_id, "owner_user_id")
    actor_id = _positive_id(created_by_user_id, "created_by_user_id")
    if not isinstance(is_disposable_test, bool):
        raise ValueError("Disposable test host flag must be a boolean.")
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
                (host_id, owner_user_id, display_name, status, created_at, created_by_user_id, is_disposable_test)
            VALUES (?, ?, ?, 'pending_pairing', ?, ?, ?)
            """,
            (host_id, owner_id, label, created_at, actor_id, int(is_disposable_test)),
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
        "is_disposable_test": is_disposable_test,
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
            WHERE expires_at < ? OR revoked_at < ? OR consumed_at < ?
            """,
            (now_epoch - 30 * 86400, now_epoch - 30 * 86400,
             now_epoch - 30 * 86400),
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
                   is_disposable_test,
                   last_heartbeat_received_at, last_heartbeat_observed_at,
                   last_heartbeat_sequence, last_heartbeat_worker_version,
                   last_heartbeat_service_state, last_heartbeat_timer_state,
                   last_heartbeat_self_check, last_heartbeat_boot_id,
                   (SELECT status FROM host_worker_test_runs t WHERE t.host_id=host_worker_hosts.host_id
                    ORDER BY completed_at DESC LIMIT 1) AS last_test_run_status,
                   (SELECT completed_at FROM host_worker_test_runs t WHERE t.host_id=host_worker_hosts.host_id
                    ORDER BY completed_at DESC LIMIT 1) AS last_test_run_completed_at,
                   (SELECT run_id FROM host_worker_test_runs t WHERE t.host_id=host_worker_hosts.host_id
                    ORDER BY completed_at DESC LIMIT 1) AS last_test_run_id,
                   (SELECT correlation_id FROM host_worker_test_runs t WHERE t.host_id=host_worker_hosts.host_id
                    ORDER BY completed_at DESC LIMIT 1) AS last_test_run_correlation_id,
                   (SELECT results_json FROM host_worker_test_runs t WHERE t.host_id=host_worker_hosts.host_id
                    ORDER BY completed_at DESC LIMIT 1) AS last_test_run_results_json,
                   (SELECT status FROM host_worker_reboot_tests r WHERE r.host_id=host_worker_hosts.host_id
                    ORDER BY started_at DESC LIMIT 1) AS last_reboot_test_status,
                   (SELECT started_at FROM host_worker_reboot_tests r WHERE r.host_id=host_worker_hosts.host_id
                    ORDER BY started_at DESC LIMIT 1) AS last_reboot_test_started_at,
                   (SELECT completed_at FROM host_worker_reboot_tests r WHERE r.host_id=host_worker_hosts.host_id
                    ORDER BY started_at DESC LIMIT 1) AS last_reboot_test_completed_at,
                   (SELECT result_json FROM host_worker_reboot_tests r WHERE r.host_id=host_worker_hosts.host_id
                    ORDER BY started_at DESC LIMIT 1) AS last_reboot_test_result_json
            FROM host_worker_hosts
            ORDER BY created_at DESC, host_id
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    records = [dict(row) for row in rows]
    now = datetime.now(UTC)
    for record in records:
        if record["status"] == "revoked":
            record["heartbeat_state"] = "unavailable"
            record["heartbeat_age_seconds"] = None
            continue
        if record["status"] not in {"paired", "verified"} or not record["last_heartbeat_received_at"]:
            record["heartbeat_state"] = "unknown"
            record["heartbeat_age_seconds"] = None
            continue
        try:
            received = datetime.fromisoformat(str(record["last_heartbeat_received_at"]))
            if received.tzinfo is None:
                received = received.replace(tzinfo=UTC)
            age = (now - received.astimezone(UTC)).total_seconds()
        except ValueError:
            age = None
        if age is None or age < -60:
            record["heartbeat_state"] = "unknown"
            record["heartbeat_age_seconds"] = None
        elif age <= 300:
            record["heartbeat_state"] = "fresh"
            record["heartbeat_age_seconds"] = max(0, int(age))
        else:
            record["heartbeat_state"] = "stale"
            record["heartbeat_age_seconds"] = int(age)
    return records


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
        was_revoked = row["status"] == "revoked"
        if not was_revoked:
            connection.execute(
                """
                UPDATE host_worker_hosts
                SET status='revoked', revoked_at=?
                WHERE host_id=? AND status!='revoked'
                """,
                (occurred_at, canonical_host_id),
            )
        token_changes = connection.execute(
            """
            UPDATE host_worker_enrolments
            SET revoked_at=?
            WHERE host_id=? AND consumed_at IS NULL AND revoked_at IS NULL
            """,
            (now_epoch, canonical_host_id),
        ).rowcount
        certificates = connection.execute(
            "SELECT serial_number FROM host_worker_certificates WHERE host_id=? AND revoked_at IS NULL",
            (canonical_host_id,),
        ).fetchall()
        certificate_changes = connection.execute(
            "UPDATE host_worker_certificates SET revoked_at=? WHERE host_id=? AND revoked_at IS NULL",
            (now_epoch, canonical_host_id),
        ).rowcount
        for certificate in certificates:
            connection.execute(
                """
                INSERT INTO host_worker_events
                    (host_id, actor_user_id, actor_type, event_type, occurred_at, request_id, reason_code)
                VALUES (?, ?, 'admin', 'certificate_revoked', ?, ?, 'host_revoked')
                """,
                (canonical_host_id, actor_id, occurred_at, certificate["serial_number"]),
            )
        if not was_revoked:
            connection.execute(
                """
                INSERT INTO host_worker_events
                    (host_id, actor_user_id, actor_type, event_type, occurred_at, reason_code)
                VALUES (?, ?, 'admin', 'host_revoked', ?, 'admin_revoked')
                """,
                (canonical_host_id, actor_id, occurred_at),
            )
        pending_reboots = connection.execute(
            "SELECT test_id FROM host_worker_reboot_tests WHERE host_id=? AND status='pending'",
            (canonical_host_id,),
        ).fetchall()
        reboot_changes = 0
        for pending_reboot in pending_reboots:
            result_json = '{"reason":"host_revoked"}'
            reboot_changes += connection.execute(
                """
                UPDATE host_worker_reboot_tests
                SET status='failed', completed_at=?, result_json=?
                WHERE test_id=? AND status='pending'
                """,
                (occurred_at, result_json, pending_reboot["test_id"]),
            ).rowcount
            connection.execute(
                """
                INSERT INTO host_worker_reboot_test_events
                    (test_id, host_id, actor_user_id, event_type, occurred_at, details_json)
                VALUES (?, ?, ?, 'failed', ?, ?)
                """,
                (pending_reboot["test_id"], canonical_host_id, actor_id, occurred_at, result_json),
            )
    return (not was_revoked) or token_changes > 0 or certificate_changes > 0 or reboot_changes > 0

def _pairing_token_hash(token: object) -> str:
    if not isinstance(token, str) or not token or len(token) > 128 or not token.isascii():
        raise ValueError("Pairing token is invalid.")
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def _validate_enrolment_row(connection, token_hash: str, now_epoch: int):
    row = connection.execute(
        """
        SELECT e.host_id, e.installation_id, e.expires_at, e.consumed_at,
               e.revoked_at, e.created_by_user_id, h.status, h.worker_id,
               u.active AS owner_active, u.role AS owner_role
        FROM host_worker_enrolments AS e
        JOIN host_worker_hosts AS h ON h.host_id=e.host_id
        JOIN users AS u ON u.id=h.owner_user_id
        WHERE e.token_hash=?
        """,
        (token_hash,),
    ).fetchone()
    if (
        row is None
        or row["expires_at"] <= now_epoch
        or row["consumed_at"] is not None
        or row["revoked_at"] is not None
        or row["status"] != "pending_pairing"
        or row["worker_id"] is not None
        or row["owner_active"] != 1
        or row["owner_role"] != "user"
        or row["installation_id"] != _installation_id(connection)
    ):
        raise HostWorkerStoreError("Pairing token is invalid, expired, consumed, revoked, or no longer eligible.")
    return row


def validate_host_worker_enrolment_token(
    token: str,
    *,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> dict[str, object]:
    """Validate a one-time token without consuming it; completion rechecks atomically."""
    token_hash = _pairing_token_hash(token)
    _, now_epoch = _timestamp()
    with _database(database_path) as connection:
        row = _validate_enrolment_row(connection, token_hash, now_epoch)
    return {
        "host_id": str(row["host_id"]),
        "installation_id": str(row["installation_id"]),
        "expires_at": int(row["expires_at"]),
    }


def complete_host_worker_enrolment(
    *,
    token: str,
    worker_id: str,
    serial_number: str,
    fingerprint_sha256: str,
    ca_fingerprint_sha256: str,
    csr_sha256: str,
    certificate_pem: str,
    ca_certificate_pem: str,
    issued_at: int,
    expires_at: int,
    protocol_version: int = 1,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> dict[str, object]:
    """Atomically consume a valid token, bind the worker and persist its certificate."""
    token_hash = _pairing_token_hash(token)
    if not isinstance(worker_id, str) or not re.fullmatch(r"[0-9a-f]{32}", worker_id):
        raise ValueError("Worker identity is invalid.")
    if (
        not isinstance(serial_number, str)
        or not serial_number.isascii()
        or not serial_number.isdigit()
        or len(serial_number) > 50
        or str(int(serial_number)) != serial_number
    ):
        raise ValueError("Certificate serial number is invalid.")
    if not isinstance(csr_sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", csr_sha256):
        raise ValueError("CSR fingerprint must be a SHA-256 hex digest.")
    for pem, field in (
        (certificate_pem, "Client certificate"),
        (ca_certificate_pem, "CA certificate"),
    ):
        if (
            not isinstance(pem, str)
            or len(pem) > 16 * 1024
            or not pem.startswith("-----BEGIN CERTIFICATE-----")
            or not pem.rstrip().endswith("-----END CERTIFICATE-----")
            or "PRIVATE KEY" in pem
        ):
            raise ValueError(f"{field} PEM is invalid or exceeds its size limit.")
    for value, field in (
        (fingerprint_sha256, "Certificate fingerprint"),
        (ca_fingerprint_sha256, "CA fingerprint"),
    ):
        if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
            raise ValueError(f"{field} must be a SHA-256 hex digest.")
    if (
        isinstance(issued_at, bool) or not isinstance(issued_at, int) or issued_at <= 0
        or isinstance(expires_at, bool) or not isinstance(expires_at, int) or expires_at <= issued_at
    ):
        raise ValueError("Certificate validity timestamps are invalid.")
    if isinstance(protocol_version, bool) or protocol_version != 1:
        raise ValueError("Unsupported Host Worker protocol version.")
    occurred_at, now_epoch = _timestamp()
    if issued_at > now_epoch + 60 or expires_at <= now_epoch or expires_at > now_epoch + 90 * 86400 + 180:
        raise ValueError("Certificate validity window is outside the permitted range.")

    with _database(database_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = _validate_enrolment_row(connection, token_hash, now_epoch)
        host_id = str(row["host_id"])
        changed = connection.execute(
            """
            UPDATE host_worker_enrolments
            SET consumed_at=?
            WHERE token_hash=? AND consumed_at IS NULL AND revoked_at IS NULL AND expires_at>?
            """,
            (now_epoch, token_hash, now_epoch),
        ).rowcount
        if changed != 1:
            raise HostWorkerStoreError("Pairing token has already been consumed or revoked.")
        updated = connection.execute(
            """
            UPDATE host_worker_hosts
            SET status='paired', worker_id=?, protocol_version=?, paired_at=?
            WHERE host_id=? AND status='pending_pairing' AND worker_id IS NULL
            """,
            (worker_id, protocol_version, occurred_at, host_id),
        ).rowcount
        if updated != 1:
            raise HostWorkerStoreError("Host is no longer eligible for pairing.")
        connection.execute(
            """
            INSERT INTO host_worker_certificates
                (serial_number, host_id, worker_id, fingerprint_sha256,
                 ca_fingerprint_sha256, issued_at, expires_at, created_by_user_id,
                 csr_sha256, certificate_pem, ca_certificate_pem)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                serial_number, host_id, worker_id, fingerprint_sha256,
                ca_fingerprint_sha256, issued_at, expires_at, row["created_by_user_id"],
                csr_sha256, certificate_pem, ca_certificate_pem,
            ),
        )
        connection.execute(
            """
            INSERT INTO host_worker_events
                (host_id, actor_type, event_type, occurred_at, request_id, reason_code)
            VALUES (?, 'worker', 'worker_paired', ?, ?, 'one_time_enrolment')
            """,
            (host_id, occurred_at, serial_number),
        )
        connection.execute(
            """
            INSERT INTO host_worker_events
                (host_id, actor_type, event_type, occurred_at, request_id, reason_code)
            VALUES (?, 'system', 'certificate_issued', ?, ?, 'client_certificate_issued')
            """,
            (host_id, occurred_at, serial_number),
        )
    return {
        "host_id": host_id,
        "installation_id": str(row["installation_id"]),
        "worker_id": worker_id,
        "serial_number": serial_number,
        "fingerprint_sha256": fingerprint_sha256,
        "ca_fingerprint_sha256": ca_fingerprint_sha256,
        "issued_at": issued_at,
        "expires_at": expires_at,
        "csr_sha256": csr_sha256,
        "certificate_pem": certificate_pem,
        "ca_certificate_pem": ca_certificate_pem,
        "status": "paired",
    }


def get_completed_host_worker_enrolment(
    *,
    token: str,
    worker_id: str,
    csr_sha256: str,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> dict[str, object] | None:
    """Return the same public certificate response for a safe short-lived retry."""
    token_hash = _pairing_token_hash(token)
    if not isinstance(worker_id, str) or not re.fullmatch(r"[0-9a-f]{32}", worker_id):
        return None
    if not isinstance(csr_sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", csr_sha256):
        return None
    _, now_epoch = _timestamp()
    with _database(database_path) as connection:
        row = connection.execute(
            """
            SELECT e.host_id, e.installation_id, e.consumed_at, e.revoked_at AS enrolment_revoked_at,
                   h.status, h.worker_id, u.active AS owner_active, u.role AS owner_role,
                   c.serial_number, c.fingerprint_sha256, c.ca_fingerprint_sha256,
                   c.issued_at, c.expires_at AS certificate_expires_at,
                   c.revoked_at AS certificate_revoked_at, c.csr_sha256,
                   c.certificate_pem, c.ca_certificate_pem
            FROM host_worker_enrolments AS e
            JOIN host_worker_hosts AS h ON h.host_id=e.host_id
            JOIN users AS u ON u.id=h.owner_user_id
            JOIN host_worker_certificates AS c
              ON c.host_id=h.host_id AND c.worker_id=h.worker_id
            WHERE e.token_hash=?
            ORDER BY c.issued_at DESC
            LIMIT 1
            """,
            (token_hash,),
        ).fetchone()
        current_installation_id = _installation_id(connection) if row is not None else None
    if (
        row is None
        or row["installation_id"] != current_installation_id
        or row["consumed_at"] is None
        or int(row["consumed_at"]) > now_epoch
        or row["enrolment_revoked_at"] is not None
        or row["status"] != "paired"
        or row["worker_id"] != worker_id
        or row["owner_active"] != 1
        or row["owner_role"] != "user"
        or now_epoch - int(row["consumed_at"]) > 24 * 3600
        or row["certificate_revoked_at"] is not None
        or int(row["certificate_expires_at"]) <= now_epoch
        or row["csr_sha256"] != csr_sha256
        or not row["certificate_pem"]
        or not row["ca_certificate_pem"]
    ):
        return None
    return {
        "host_id": str(row["host_id"]),
        "installation_id": str(row["installation_id"]),
        "worker_id": str(row["worker_id"]),
        "serial_number": str(row["serial_number"]),
        "fingerprint_sha256": str(row["fingerprint_sha256"]),
        "ca_fingerprint_sha256": str(row["ca_fingerprint_sha256"]),
        "issued_at": int(row["issued_at"]),
        "expires_at": int(row["certificate_expires_at"]),
        "csr_sha256": str(row["csr_sha256"]),
        "certificate_pem": str(row["certificate_pem"]),
        "ca_certificate_pem": str(row["ca_certificate_pem"]),
        "status": "paired",
    }



def get_active_host_worker_certificate_binding(
    *,
    certificate_fingerprint_sha256: str,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> dict[str, object] | None:
    """Resolve the active host binding for a proxy-verified client certificate."""
    if not isinstance(certificate_fingerprint_sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", certificate_fingerprint_sha256):
        raise ValueError("Client certificate fingerprint is invalid.")
    _, now_epoch = _timestamp()
    with _database(database_path) as connection:
        installation_id = _installation_id(connection)
        row = connection.execute(
            """
            SELECT h.host_id, h.worker_id, h.status, h.owner_user_id,
                   u.active AS owner_active, u.role AS owner_role,
                   c.serial_number, c.ca_fingerprint_sha256, c.expires_at, c.revoked_at
            FROM host_worker_hosts AS h
            JOIN users AS u ON u.id=h.owner_user_id
            JOIN host_worker_certificates AS c ON c.host_id=h.host_id AND c.worker_id=h.worker_id
            WHERE c.fingerprint_sha256=?
            LIMIT 1
            """,
            (certificate_fingerprint_sha256,),
        ).fetchone()
    if (
        row is None or row["status"] not in {"paired", "verified"}
        or row["owner_active"] != 1 or row["owner_role"] != "user"
        or row["revoked_at"] is not None or int(row["expires_at"]) <= now_epoch
    ):
        return None
    return {
        "host_id": str(row["host_id"]),
        "worker_id": str(row["worker_id"]),
        "installation_id": installation_id,
        "serial_number": str(row["serial_number"]),
        "ca_fingerprint_sha256": str(row["ca_fingerprint_sha256"]),
        "expires_at": int(row["expires_at"]),
    }



def list_host_worker_certificate_serials(
    *, host_id: str, database_path: Path = DEFAULT_DATABASE_PATH
) -> list[str]:
    """Return all issued serials for a host so signer revocation can be retried idempotently."""
    try:
        canonical_host_id = str(uuid.UUID(host_id))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValueError("Host identity is invalid.") from exc
    with _database(database_path) as connection:
        rows = connection.execute(
            "SELECT serial_number FROM host_worker_certificates WHERE host_id=? ORDER BY issued_at",
            (canonical_host_id,),
        ).fetchall()
    return [str(row["serial_number"]) for row in rows]


def complete_host_worker_certificate_renewal(
    *,
    current_certificate_fingerprint_sha256: str,
    worker_id: str,
    csr_sha256: str,
    serial_number: str,
    fingerprint_sha256: str,
    ca_fingerprint_sha256: str,
    issued_at: int,
    expires_at: int,
    certificate_pem: str,
    ca_certificate_pem: str,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> dict[str, object]:
    """Persist an idempotent renewal only for a currently active mTLS certificate."""
    for value, label in (
        (current_certificate_fingerprint_sha256, "current certificate fingerprint"),
        (fingerprint_sha256, "new certificate fingerprint"),
        (ca_fingerprint_sha256, "CA fingerprint"),
        (csr_sha256, "CSR digest"),
    ):
        if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
            raise ValueError(f"{label} is invalid.")
    if not isinstance(worker_id, str) or not re.fullmatch(r"[0-9a-f]{32}", worker_id):
        raise ValueError("Worker identity is invalid.")
    if not isinstance(serial_number, str) or not re.fullmatch(r"[1-9][0-9]{0,49}", serial_number):
        raise ValueError("Certificate serial is invalid.")
    if isinstance(issued_at, bool) or not isinstance(issued_at, int) or issued_at < 1:
        raise ValueError("Certificate issue time is invalid.")
    if isinstance(expires_at, bool) or not isinstance(expires_at, int) or expires_at <= issued_at:
        raise ValueError("Certificate expiry is invalid.")
    if not isinstance(certificate_pem, str) or not 64 <= len(certificate_pem) <= 16 * 1024:
        raise ValueError("Certificate chain is invalid.")
    if not isinstance(ca_certificate_pem, str) or not 64 <= len(ca_certificate_pem) <= 64 * 1024:
        raise ValueError("CA certificate is invalid.")
    _, now_epoch = _timestamp()
    if issued_at > now_epoch + 60 or expires_at <= now_epoch:
        raise ValueError("Renewed certificate validity is outside the permitted time window.")

    with _database(database_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        installation_id = _installation_id(connection)
        current = connection.execute(
            """
            SELECT h.host_id, h.worker_id, h.status, h.owner_user_id,
                   u.active AS owner_active, u.role AS owner_role,
                   c.revoked_at, c.expires_at, c.issued_at
            FROM host_worker_hosts AS h
            JOIN users AS u ON u.id=h.owner_user_id
            JOIN host_worker_certificates AS c ON c.host_id=h.host_id AND c.worker_id=h.worker_id
            WHERE c.fingerprint_sha256=?
            LIMIT 1
            """,
            (current_certificate_fingerprint_sha256,),
        ).fetchone()
        if (
            current is None or current["status"] not in {"paired", "verified"}
            or current["worker_id"] != worker_id or current["revoked_at"] is not None
            or int(current["expires_at"]) <= now_epoch
            or current["owner_active"] != 1 or current["owner_role"] != "user"
        ):
            raise HostWorkerStoreError("Current worker certificate is not active for renewal.")
        existing = connection.execute(
            """
            SELECT c.serial_number, c.fingerprint_sha256, c.ca_fingerprint_sha256, c.issued_at,
                   c.expires_at, c.revoked_at, c.csr_sha256, c.certificate_pem, c.ca_certificate_pem
            FROM host_worker_certificate_renewals AS r
            JOIN host_worker_certificates AS c ON c.serial_number=r.new_certificate_serial_number
            WHERE r.current_certificate_fingerprint_sha256=? AND r.csr_sha256=?
            LIMIT 1
            """,
            (current_certificate_fingerprint_sha256, csr_sha256),
        ).fetchone()
        if existing is not None and existing["revoked_at"] is None and int(existing["expires_at"]) > now_epoch:
            return {
                "host_id": str(current["host_id"]), "installation_id": installation_id,
                "worker_id": worker_id, "serial_number": str(existing["serial_number"]),
                "fingerprint_sha256": str(existing["fingerprint_sha256"]),
                "ca_fingerprint_sha256": str(existing["ca_fingerprint_sha256"]),
                "issued_at": int(existing["issued_at"]), "expires_at": int(existing["expires_at"]),
                "csr_sha256": str(existing["csr_sha256"]),
                "certificate_pem": str(existing["certificate_pem"]),
                "ca_certificate_pem": str(existing["ca_certificate_pem"]), "status": str(current["status"]),
            }
        if existing is not None:
            connection.execute(
                "DELETE FROM host_worker_certificate_renewals WHERE current_certificate_fingerprint_sha256=? AND csr_sha256=?",
                (current_certificate_fingerprint_sha256, csr_sha256),
            )
        connection.execute(
            """
            INSERT INTO host_worker_certificates
                (serial_number, host_id, worker_id, fingerprint_sha256, ca_fingerprint_sha256,
                 issued_at, expires_at, revoked_at, created_by_user_id, csr_sha256,
                 certificate_pem, ca_certificate_pem)
            VALUES (?, ?, ?, ?, ?, ?, ?, NULL, ?, ?, ?, ?)
            """,
            (
                serial_number, current["host_id"], worker_id, fingerprint_sha256,
                ca_fingerprint_sha256, issued_at, expires_at, current["owner_user_id"],
                csr_sha256, certificate_pem, ca_certificate_pem,
            ),
        )
        connection.execute(
            """
            INSERT INTO host_worker_certificate_renewals
                (current_certificate_fingerprint_sha256, csr_sha256, new_certificate_serial_number, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (current_certificate_fingerprint_sha256, csr_sha256, serial_number, now_epoch),
        )
        return {
            "host_id": str(current["host_id"]), "installation_id": installation_id,
            "worker_id": worker_id, "serial_number": serial_number,
            "fingerprint_sha256": fingerprint_sha256, "ca_fingerprint_sha256": ca_fingerprint_sha256,
            "issued_at": issued_at, "expires_at": expires_at, "csr_sha256": csr_sha256,
            "certificate_pem": certificate_pem, "ca_certificate_pem": ca_certificate_pem,
            "status": str(current["status"]),
        }

def record_authenticated_host_worker_heartbeat(
    *,
    certificate_fingerprint_sha256: str,
    worker_id: str,
    host_id: str,
    installation_id: str,
    request_id: str,
    sequence: int,
    observed_at: int,
    boot_id: str | None,
    worker_version: str,
    service_state: str,
    timer_state: str,
    self_check: str,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> dict[str, object]:
    """Atomically verify a live certificate binding and record one fresh heartbeat.

    The caller must authenticate the reverse-proxy peer and require the proxy's
    mTLS-verified marker before calling this function. This function independently
    checks the exact certificate fingerprint against the active host inventory.
    """
    if not isinstance(certificate_fingerprint_sha256, str) or not re.fullmatch(
        r"[0-9a-f]{64}", certificate_fingerprint_sha256
    ):
        raise ValueError("Client certificate fingerprint is invalid.")
    if not isinstance(worker_id, str) or not re.fullmatch(r"[0-9a-f]{32}", worker_id):
        raise ValueError("Worker identity is invalid.")
    try:
        canonical_host_id = str(uuid.UUID(host_id))
    except (ValueError, AttributeError) as exc:
        raise ValueError("Host identity is invalid.") from exc
    if not isinstance(installation_id, str) or not installation_id.isascii() or not 1 <= len(installation_id) <= 128:
        raise ValueError("Installation identity is invalid.")
    if not isinstance(request_id, str) or not re.fullmatch(r"[0-9a-f]{32}", request_id):
        raise ValueError("Heartbeat request ID must be 128-bit lowercase hexadecimal.")
    for value, field, minimum in ((sequence, "sequence", 1), (observed_at, "observed_at", 1)):
        if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
            raise ValueError(f"{field} must be a positive integer.")
    if boot_id is None:
        canonical_boot_id = None
    else:
        try:
            canonical_boot_id = str(uuid.UUID(boot_id))
        except (ValueError, TypeError, AttributeError) as exc:
            raise ValueError("Heartbeat boot identity is invalid.") from exc
    if not isinstance(worker_version, str) or not re.fullmatch(r"[0-9A-Za-z][0-9A-Za-z.+_-]{0,31}", worker_version):
        raise ValueError("Worker version is invalid.")
    if service_state not in {"active", "inactive", "failed", "unknown"}:
        raise ValueError("Worker service state is invalid.")
    if timer_state not in {"active", "inactive", "failed", "unknown"}:
        raise ValueError("Worker timer state is invalid.")
    if self_check not in {"pass", "fail", "unknown"}:
        raise ValueError("Worker self-check state is invalid.")

    occurred_at, now_epoch = _timestamp()
    if observed_at > now_epoch + 60 or observed_at < now_epoch - 300:
        raise ValueError("Heartbeat observation time is outside the permitted clock-skew window.")

    with _database(database_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        installation = _installation_id(connection)
        row = connection.execute(
            """
            SELECT h.host_id, h.worker_id, h.status, h.last_heartbeat_sequence,
                   h.owner_user_id, u.active AS owner_active, u.role AS owner_role,
                   c.serial_number, c.expires_at, c.revoked_at AS certificate_revoked_at
            FROM host_worker_hosts AS h
            JOIN users AS u ON u.id=h.owner_user_id
            JOIN host_worker_certificates AS c ON c.host_id=h.host_id AND c.worker_id=h.worker_id
            WHERE c.fingerprint_sha256=? AND c.revoked_at IS NULL
            ORDER BY c.issued_at DESC
            LIMIT 1
            """,
            (certificate_fingerprint_sha256,),
        ).fetchone()
        if (
            row is None
            or row["status"] not in {"paired", "verified"}
            or row["worker_id"] != worker_id
            or row["host_id"] != canonical_host_id
            or installation != installation_id
            or row["owner_active"] != 1
            or row["owner_role"] != "user"
            or int(row["expires_at"]) <= now_epoch
        ):
            raise HostWorkerStoreError("Client certificate is not active for this host and installation.")
        previous_sequence = int(row["last_heartbeat_sequence"])
        if sequence <= previous_sequence:
            raise HostWorkerStoreError("Heartbeat sequence is stale or has already been received.")
        # Keep replay evidence bounded. The monotonic per-host sequence stored
        # on the host row remains the durable barrier after old IDs expire.
        connection.execute(
            "DELETE FROM host_worker_heartbeat_replays WHERE received_at < ?",
            (now_epoch - 7 * 86400,),
        )
        try:
            connection.execute(
                """
                INSERT INTO host_worker_heartbeat_replays(request_id, host_id, sequence, received_at)
                VALUES (?, ?, ?, ?)
                """,
                (request_id, canonical_host_id, sequence, now_epoch),
            )
        except sqlite3.IntegrityError as exc:
            # Unique request ID and per-host sequence constraints are replay barriers.
            raise HostWorkerStoreError("Heartbeat request has already been received.") from exc
        updated = connection.execute(
            """
            UPDATE host_worker_hosts
            SET last_heartbeat_received_at=?,
                last_heartbeat_observed_at=?,
                last_heartbeat_sequence=?,
                last_heartbeat_boot_id=?,
                last_heartbeat_worker_version=?,
                last_heartbeat_service_state=?,
                last_heartbeat_timer_state=?,
                last_heartbeat_self_check=?
            WHERE host_id=? AND status IN ('paired', 'verified') AND last_heartbeat_sequence<?
            """,
            (
                occurred_at,
                datetime.fromtimestamp(observed_at, UTC).isoformat(),
                sequence,
                canonical_boot_id,
                worker_version,
                service_state,
                timer_state,
                self_check,
                canonical_host_id,
                sequence,
            ),
        ).rowcount
        if updated != 1:
            raise HostWorkerStoreError("Host heartbeat state changed during receipt.")
        connection.execute(
            """
            INSERT INTO host_worker_events
                (host_id, actor_type, event_type, occurred_at, request_id, reason_code)
            VALUES (?, 'worker', 'heartbeat_received', ?, ?, 'authenticated_mtls')
            """,
            (canonical_host_id, occurred_at, request_id),
        )
    return {
        "host_id": canonical_host_id,
        "worker_id": worker_id,
        "sequence": sequence,
        "received_at": occurred_at,
        "observed_at": datetime.fromtimestamp(observed_at, UTC).isoformat(),
        "boot_id": canonical_boot_id,
        "worker_version": worker_version,
        "service_state": service_state,
        "timer_state": timer_state,
        "self_check": self_check,
        "status": str(row["status"]),
    }



def run_host_worker_test_centre_verification(
    *,
    host_id: str,
    requested_by_user_id: int,
    expected_worker_version: str,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> dict[str, object]:
    """Evaluate the latest authenticated heartbeat and record a Test Centre run.

    This is an evidence evaluation, not a remote command runner. It never asks
    the worker to execute commands or changes customer services.
    """
    actor_id = _positive_id(requested_by_user_id, "requested_by_user_id")
    try:
        canonical_host_id = str(uuid.UUID(host_id))
    except (ValueError, AttributeError, TypeError) as exc:
        raise ValueError("Host identifier is invalid.") from exc
    if not isinstance(expected_worker_version, str) or not re.fullmatch(
        r"[0-9A-Za-z][0-9A-Za-z.+_-]{0,31}", expected_worker_version
    ):
        raise ValueError("Expected Host Worker version is invalid.")

    now_text, now_epoch = _timestamp()
    run_id = str(uuid.uuid4())
    correlation_id = str(uuid.uuid4())
    freshness_seconds = 300

    def _parse_timestamp(value: object) -> datetime | None:
        if not isinstance(value, str) or not value:
            return None
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError:
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        return parsed.astimezone(UTC)

    with _database(database_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        _require_active_admin(connection, actor_id)
        installation_id = _installation_id(connection)
        row = connection.execute(
            """
            SELECT h.host_id, h.status, h.worker_id, h.protocol_version,
                   h.last_heartbeat_received_at, h.last_heartbeat_observed_at,
                   h.last_heartbeat_sequence, h.last_heartbeat_worker_version,
                   h.last_heartbeat_service_state, h.last_heartbeat_timer_state,
                   h.last_heartbeat_self_check, h.last_heartbeat_worker_version, h.last_heartbeat_boot_id,
                   u.active AS owner_active, u.role AS owner_role,
                   EXISTS(
                       SELECT 1 FROM host_worker_certificates c
                       WHERE c.host_id=h.host_id AND c.worker_id=h.worker_id
                         AND c.revoked_at IS NULL AND c.expires_at>?
                   ) AS active_certificate,
                   EXISTS(
                       SELECT 1 FROM host_worker_enrolments e
                       WHERE e.host_id=h.host_id AND e.installation_id=?
                         AND e.consumed_at IS NOT NULL AND e.revoked_at IS NULL
                   ) AS current_installation
            FROM host_worker_hosts h
            JOIN users u ON u.id=h.owner_user_id
            WHERE h.host_id=?
            """,
            (now_epoch, installation_id, canonical_host_id),
        ).fetchone()
        if row is None:
            raise LookupError("Host record not found.")

        received_at = _parse_timestamp(row["last_heartbeat_received_at"])
        observed_at = _parse_timestamp(row["last_heartbeat_observed_at"])
        age_seconds = (datetime.fromtimestamp(now_epoch, UTC) - received_at).total_seconds() if received_at else None
        clock_skew_seconds = abs((received_at - observed_at).total_seconds()) if received_at and observed_at else None

        checks = []

        def add_check(check_id: str, passed: bool, message: str, observed: object) -> None:
            checks.append({
                "check_id": check_id,
                "status": "passed" if passed else "failed",
                "message": message,
                "observed": observed,
                "checked_at": now_text,
            })

        add_check(
            "host_pairing",
            row["status"] in {"paired", "verified"} and bool(row["worker_id"]),
            "Host has a paired worker identity." if row["status"] in {"paired", "verified"} else "Host is not paired or has been revoked.",
            row["status"],
        )
        add_check(
            "protocol_version",
            row["protocol_version"] == 1,
            "Worker protocol version is supported." if row["protocol_version"] == 1 else "Worker protocol version is missing or unsupported.",
            row["protocol_version"],
        )
        add_check(
            "owner_account",
            row["owner_active"] == 1 and row["owner_role"] == "user",
            "Customer owner account is active." if row["owner_active"] == 1 and row["owner_role"] == "user" else "Customer owner account is inactive or invalid.",
            {"active": bool(row["owner_active"]), "role": row["owner_role"]},
        )
        add_check(
            "certificate_active",
            bool(row["active_certificate"]),
            "A current, unrevoked client certificate is registered." if row["active_certificate"] else "No active client certificate is registered.",
            bool(row["active_certificate"]),
        )
        add_check(
            "installation_binding",
            bool(row["current_installation"]),
            "Worker enrolment is bound to this Orinoco installation." if row["current_installation"] else "Worker enrolment does not match the current Orinoco installation.",
            bool(row["current_installation"]),
        )
        fresh = age_seconds is not None and -60 <= age_seconds <= freshness_seconds
        add_check(
            "heartbeat_freshness",
            fresh,
            "Authenticated heartbeat is fresh." if fresh else "No heartbeat has been received recently; wait for the worker timer or investigate connectivity.",
            {"received_at": row["last_heartbeat_received_at"], "age_seconds": age_seconds, "maximum_age_seconds": freshness_seconds},
        )
        try:
            boot_id_valid = bool(row["last_heartbeat_boot_id"]) and str(
                uuid.UUID(str(row["last_heartbeat_boot_id"]))
            ) == str(row["last_heartbeat_boot_id"])
        except (ValueError, TypeError, AttributeError):
            boot_id_valid = False
        add_check(
            "heartbeat_boot_identity",
            boot_id_valid,
            "A stable kernel boot identity is present for reboot acceptance." if boot_id_valid else "Worker boot identity is missing or invalid.",
            "present" if boot_id_valid else "missing",
        )
        add_check(
            "heartbeat_sequence",
            int(row["last_heartbeat_sequence"] or 0) > 0,
            "A monotonic heartbeat sequence has been recorded." if int(row["last_heartbeat_sequence"] or 0) > 0 else "No authenticated heartbeat sequence has been recorded.",
            int(row["last_heartbeat_sequence"] or 0),
        )
        add_check(
            "worker_version",
            row["last_heartbeat_worker_version"] == expected_worker_version,
            "Worker version matches the configured release." if row["last_heartbeat_worker_version"] == expected_worker_version else "Installed worker version does not match the configured release.",
            {"observed": row["last_heartbeat_worker_version"], "expected": expected_worker_version},
        )
        add_check(
            "worker_service",
            row["last_heartbeat_service_state"] == "active",
            "Worker service reported active." if row["last_heartbeat_service_state"] == "active" else "Worker service is not reporting active.",
            row["last_heartbeat_service_state"],
        )
        add_check(
            "worker_timer",
            row["last_heartbeat_timer_state"] == "active",
            "Worker timer reported active." if row["last_heartbeat_timer_state"] == "active" else "Worker timer is not reporting active.",
            row["last_heartbeat_timer_state"],
        )
        add_check(
            "worker_self_check",
            row["last_heartbeat_self_check"] == "pass",
            "Worker self-check passed." if row["last_heartbeat_self_check"] == "pass" else "Worker self-check has not passed.",
            row["last_heartbeat_self_check"],
        )
        clock_ok = clock_skew_seconds is not None and clock_skew_seconds <= 300
        add_check(
            "heartbeat_clock",
            clock_ok,
            "Worker and server heartbeat timestamps are within five minutes." if clock_ok else "Worker observation timestamp is missing or differs from receipt time by more than five minutes.",
            {"observed_at": row["last_heartbeat_observed_at"], "difference_seconds": clock_skew_seconds},
        )

        passed = all(check["status"] == "passed" for check in checks)
        run_status = "passed" if passed else "failed"
        results_json = json.dumps(checks, separators=(",", ":"), sort_keys=True)
        if len(results_json) > 16384:
            raise ValueError("Test Centre result exceeded its size limit.")

        if row["status"] in {"paired", "verified"}:
            if passed:
                connection.execute(
                    "UPDATE host_worker_hosts SET status='verified', verified_at=? WHERE host_id=? AND status IN ('paired','verified')",
                    (now_text, canonical_host_id),
                )
                connection.execute(
                    """
                    INSERT INTO host_worker_events
                        (host_id, actor_user_id, actor_type, event_type, occurred_at, request_id, reason_code)
                    VALUES (?, ?, 'admin', 'worker_verified', ?, ?, 'test_centre_pass')
                    """,
                    (canonical_host_id, actor_id, now_text, correlation_id),
                )
            else:
                connection.execute(
                    "UPDATE host_worker_hosts SET status='paired', verified_at=NULL WHERE host_id=? AND status='verified'",
                    (canonical_host_id,),
                )

        connection.execute(
            """
            INSERT INTO host_worker_test_runs
                (run_id, host_id, actor_user_id, correlation_id, status,
                 started_at, completed_at, results_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (run_id, canonical_host_id, actor_id, correlation_id, run_status, now_text, now_text, results_json),
        )
        retention_cutoff = (datetime.now(UTC) - timedelta(days=90)).isoformat()
        connection.execute(
            "DELETE FROM host_worker_test_runs WHERE completed_at < ?",
            (retention_cutoff,),
        )

    return {
        "run_id": run_id,
        "correlation_id": correlation_id,
        "host_id": canonical_host_id,
        "status": run_status,
        "verified": passed,
        "started_at": now_text,
        "completed_at": now_text,
        "checks": checks,
    }


def start_host_worker_reboot_acceptance(
    *,
    host_id: str,
    requested_by_user_id: int,
    expected_worker_version: str,
    ttl_seconds: int = 1800,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> dict[str, object]:
    """Record a reboot baseline for an explicitly disposable test host.

    This never reboots or controls the host. An administrator performs the
    reboot through the provider/host console, then asks Test Centre to verify
    a fresh heartbeat from a different kernel boot identity.
    """
    actor_id = _positive_id(requested_by_user_id, "requested_by_user_id")
    try:
        canonical_host_id = str(uuid.UUID(host_id))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValueError("Host identifier is invalid.") from exc
    if isinstance(ttl_seconds, bool) or not isinstance(ttl_seconds, int) or not 60 <= ttl_seconds <= 3600:
        raise ValueError("Reboot acceptance lifetime must be between 60 and 3600 seconds.")

    started_at, now_epoch = _timestamp()
    test_id = str(uuid.uuid4())
    expires_at = now_epoch + ttl_seconds
    with _database(database_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        _require_active_admin(connection, actor_id)
        host = connection.execute(
            """
            SELECT h.status, h.is_disposable_test, h.last_heartbeat_boot_id,
                   h.last_heartbeat_sequence, h.last_heartbeat_received_at,
                   h.last_heartbeat_worker_version
            FROM host_worker_hosts h
            WHERE h.host_id=?
            """,
            (canonical_host_id,),
        ).fetchone()
        if host is None:
            raise LookupError("Host record not found.")
        if host["is_disposable_test"] != 1:
            raise HostWorkerStoreError("Reboot acceptance is restricted to explicitly designated disposable test hosts.")
        if host["status"] not in {"paired", "verified"}:
            raise HostWorkerStoreError("Host must be paired before reboot acceptance can start.")
        if not isinstance(expected_worker_version, str) or not expected_worker_version:
            raise ValueError("Expected Host Worker version is unavailable.")
        if host["last_heartbeat_worker_version"] != expected_worker_version:
            raise HostWorkerStoreError("Update the Host Worker to the current supported version before reboot acceptance.")
        try:
            baseline_boot_id = str(uuid.UUID(str(host["last_heartbeat_boot_id"])))
        except (ValueError, TypeError, AttributeError) as exc:
            raise HostWorkerStoreError("A valid authenticated heartbeat boot identity is required before reboot acceptance.") from exc
        if int(host["last_heartbeat_sequence"] or 0) <= 0 or not host["last_heartbeat_received_at"]:
            raise HostWorkerStoreError("A fresh authenticated heartbeat is required before reboot acceptance.")
        try:
            received = datetime.fromisoformat(str(host["last_heartbeat_received_at"]))
            if received.tzinfo is None:
                received = received.replace(tzinfo=UTC)
            age = (datetime.now(UTC) - received.astimezone(UTC)).total_seconds()
        except ValueError:
            age = float("inf")
        if age < -60 or age > 300:
            raise HostWorkerStoreError("The latest heartbeat is not fresh enough to establish a reboot baseline.")

        expired_runs = connection.execute(
            """
            SELECT test_id FROM host_worker_reboot_tests
            WHERE host_id=? AND status='pending' AND expires_at<=?
            """,
            (canonical_host_id, now_epoch),
        ).fetchall()
        connection.execute(
            """
            UPDATE host_worker_reboot_tests
            SET status='expired', completed_at=?, result_json=?
            WHERE host_id=? AND status='pending' AND expires_at<=?
            """,
            (started_at, json.dumps({"reason": "expired_before_new_run"}), canonical_host_id, now_epoch),
        )
        for expired_run in expired_runs:
            connection.execute(
                """
                INSERT INTO host_worker_reboot_test_events
                    (test_id, host_id, actor_user_id, event_type, occurred_at, details_json)
                VALUES (?, ?, ?, 'expired', ?, ?)
                """,
                (expired_run["test_id"], canonical_host_id, actor_id, started_at,
                 json.dumps({"reason": "expired_before_new_run"})),
            )
        pending = connection.execute(
            "SELECT test_id FROM host_worker_reboot_tests WHERE host_id=? AND status='pending' LIMIT 1",
            (canonical_host_id,),
        ).fetchone()
        if pending is not None:
            raise HostWorkerStoreError("A reboot acceptance run is already pending for this host.")
        connection.execute(
            """
            INSERT INTO host_worker_reboot_tests
                (test_id, host_id, actor_user_id, baseline_boot_id, baseline_sequence,
                 started_at, expires_at, status)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'pending')
            """,
            (
                test_id,
                canonical_host_id,
                actor_id,
                baseline_boot_id,
                int(host["last_heartbeat_sequence"]),
                started_at,
                expires_at,
            ),
        )
        connection.execute(
            """
            INSERT INTO host_worker_reboot_test_events
                (test_id, host_id, actor_user_id, event_type, occurred_at, details_json)
            VALUES (?, ?, ?, 'started', ?, ?)
            """,
            (
                test_id,
                canonical_host_id,
                actor_id,
                started_at,
                json.dumps({"baseline_sequence": int(host["last_heartbeat_sequence"])}),
            ),
        )
    return {
        "test_id": test_id,
        "host_id": canonical_host_id,
        "status": "pending",
        "started_at": started_at,
        "expires_at": datetime.fromtimestamp(expires_at, UTC).isoformat(),
        "instructions": "Reboot this disposable VM using its provider or host console. Orinoco will not reboot it. After the worker returns and sends a fresh heartbeat, run the Test Centre check.",
    }


def verify_host_worker_reboot_acceptance(
    *,
    host_id: str,
    requested_by_user_id: int,
    expected_worker_version: str,
    database_path: Path = DEFAULT_DATABASE_PATH,
) -> dict[str, object]:
    """Verify a new kernel boot identity after an administrator-performed reboot."""
    actor_id = _positive_id(requested_by_user_id, "requested_by_user_id")
    try:
        canonical_host_id = str(uuid.UUID(host_id))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValueError("Host identifier is invalid.") from exc
    if not isinstance(expected_worker_version, str) or not expected_worker_version:
        raise ValueError("Expected Host Worker version is unavailable.")

    now_text, now_epoch = _timestamp()
    with _database(database_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        _require_active_admin(connection, actor_id)
        test = connection.execute(
            """
            SELECT test_id, baseline_boot_id, baseline_sequence, expires_at
            FROM host_worker_reboot_tests
            WHERE host_id=? AND status='pending'
            ORDER BY started_at DESC LIMIT 1
            """,
            (canonical_host_id,),
        ).fetchone()
        if test is None:
            raise LookupError("No pending reboot acceptance run exists for this host.")
        if int(test["expires_at"]) <= now_epoch:
            result = {"reason": "reboot_acceptance_expired"}
            connection.execute(
                """
                UPDATE host_worker_reboot_tests
                SET status='expired', completed_at=?, result_json=?
                WHERE test_id=? AND status='pending'
                """,
                (now_text, json.dumps(result), test["test_id"]),
            )
            connection.execute(
                """
                INSERT INTO host_worker_reboot_test_events
                    (test_id, host_id, actor_user_id, event_type, occurred_at, details_json)
                VALUES (?, ?, ?, 'expired', ?, ?)
                """,
                (test["test_id"], canonical_host_id, actor_id, now_text, json.dumps(result)),
            )
            return {
                "test_id": str(test["test_id"]),
                "status": "expired",
                "verified": False,
                "message": "The reboot acceptance window expired. Start a new run after confirming the VM is ready.",
            }

        host = connection.execute(
            """
            SELECT h.status, h.is_disposable_test, h.last_heartbeat_boot_id,
                   h.last_heartbeat_sequence, h.last_heartbeat_received_at,
                   h.last_heartbeat_worker_version,
                   h.last_heartbeat_service_state, h.last_heartbeat_timer_state,
                   h.last_heartbeat_self_check
            FROM host_worker_hosts h WHERE h.host_id=?
            """,
            (canonical_host_id,),
        ).fetchone()
        if host is None:
            raise LookupError("Host record not found.")
        if host["status"] not in {"paired", "verified"} or host["is_disposable_test"] != 1:
            failure = {"reason": "host_no_longer_eligible_for_reboot_acceptance"}
            result_json = json.dumps(failure)
            connection.execute(
                """
                UPDATE host_worker_reboot_tests
                SET status='failed', completed_at=?, result_json=?
                WHERE test_id=? AND status='pending'
                """,
                (now_text, result_json, test["test_id"]),
            )
            connection.execute(
                """
                INSERT INTO host_worker_reboot_test_events
                    (test_id, host_id, actor_user_id, event_type, occurred_at, details_json)
                VALUES (?, ?, ?, 'failed', ?, ?)
                """,
                (test["test_id"], canonical_host_id, actor_id, now_text, result_json),
            )
            return {
                "test_id": str(test["test_id"]),
                "status": "failed",
                "verified": False,
                "message": "Host is no longer eligible for disposable reboot acceptance.",
            }
        try:
            received = datetime.fromisoformat(str(host["last_heartbeat_received_at"]))
            if received.tzinfo is None:
                received = received.replace(tzinfo=UTC)
            age = (datetime.now(UTC) - received.astimezone(UTC)).total_seconds()
        except (TypeError, ValueError):
            age = float("inf")
        sequence = int(host["last_heartbeat_sequence"] or 0)
        if age < -60 or age > 300 or sequence <= int(test["baseline_sequence"]):
            return {
                "test_id": str(test["test_id"]),
                "status": "waiting_for_heartbeat",
                "verified": False,
                "message": "Waiting for a fresh heartbeat after the reboot. The VM has not yet supplied new post-baseline evidence.",
            }
        try:
            current_boot_id = str(uuid.UUID(str(host["last_heartbeat_boot_id"])))
        except (ValueError, TypeError, AttributeError):
            return {
                "test_id": str(test["test_id"]),
                "status": "waiting_for_heartbeat",
                "verified": False,
                "message": "The latest heartbeat does not contain a valid kernel boot identity yet.",
            }
        if current_boot_id == str(test["baseline_boot_id"]):
            return {
                "test_id": str(test["test_id"]),
                "status": "waiting_for_reboot",
                "verified": False,
                "message": "A fresh heartbeat arrived, but it still reports the original boot identity. Reboot the disposable VM and check again.",
            }

        checks = [
            {
                "id": "worker_version_current",
                "status": "passed" if host["last_heartbeat_worker_version"] == expected_worker_version else "failed",
                "message": "Worker version matches the current supported release." if host["last_heartbeat_worker_version"] == expected_worker_version else "Worker version does not match the current supported release.",
            },
            {
                "id": "boot_identity_changed",
                "status": "passed",
                "message": "The kernel boot identity changed after the recorded baseline.",
            },
            {
                "id": "worker_service_active",
                "status": "passed" if host["last_heartbeat_service_state"] == "active" else "failed",
                "message": "Worker service is active after reboot." if host["last_heartbeat_service_state"] == "active" else "Worker service is not active after reboot.",
            },
            {
                "id": "worker_timer_active",
                "status": "passed" if host["last_heartbeat_timer_state"] == "active" else "failed",
                "message": "Worker timer is active after reboot." if host["last_heartbeat_timer_state"] == "active" else "Worker timer is not active after reboot.",
            },
            {
                "id": "worker_self_check",
                "status": "passed" if host["last_heartbeat_self_check"] == "pass" else "failed",
                "message": "Worker self-check passed after reboot." if host["last_heartbeat_self_check"] == "pass" else "Worker self-check did not pass after reboot.",
            },
        ]
        passed = all(item["status"] == "passed" for item in checks)
        status = "passed" if passed else "failed"
        result_json = json.dumps(checks, separators=(",", ":"), sort_keys=True)
        connection.execute(
            """
            UPDATE host_worker_reboot_tests
            SET status=?, completed_at=?, result_json=?
            WHERE test_id=? AND status='pending'
            """,
            (status, now_text, result_json, test["test_id"]),
        )
        connection.execute(
            """
            INSERT INTO host_worker_reboot_test_events
                (test_id, host_id, actor_user_id, event_type, occurred_at, details_json)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (test["test_id"], canonical_host_id, actor_id, status, now_text, result_json),
        )
    return {
        "test_id": str(test["test_id"]),
        "status": status,
        "verified": passed,
        "completed_at": now_text,
        "checks": checks,
        "message": "Disposable VM reboot acceptance passed." if passed else "The VM rebooted, but one or more worker service checks failed.",
    }
