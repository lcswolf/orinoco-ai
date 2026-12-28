"""Orinoco-side persistence for Host Worker inventory and enrolment.

This control-plane store is deliberately separate from the standalone worker
package. It stores one-time token hashes, non-secret host metadata and public
certificate metadata. It never stores worker private keys or CA private keys.
"""
from __future__ import annotations

import hashlib
import re
import sqlite3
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
                   last_heartbeat_received_at, last_heartbeat_observed_at,
                   last_heartbeat_sequence, last_heartbeat_worker_version,
                   last_heartbeat_service_state, last_heartbeat_timer_state,
                   last_heartbeat_self_check,
                   (SELECT status FROM host_worker_test_runs t WHERE t.host_id=host_worker_hosts.host_id
                    ORDER BY completed_at DESC LIMIT 1) AS last_test_run_status,
                   (SELECT completed_at FROM host_worker_test_runs t WHERE t.host_id=host_worker_hosts.host_id
                    ORDER BY completed_at DESC LIMIT 1) AS last_test_run_completed_at,
                   (SELECT results_json FROM host_worker_test_runs t WHERE t.host_id=host_worker_hosts.host_id
                    ORDER BY completed_at DESC LIMIT 1) AS last_test_run_results_json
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
    return (not was_revoked) or token_changes > 0 or certificate_changes > 0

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


def record_authenticated_host_worker_heartbeat(
    *,
    certificate_fingerprint_sha256: str,
    worker_id: str,
    host_id: str,
    installation_id: str,
    request_id: str,
    sequence: int,
    observed_at: int,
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
            or row["status"] != "paired"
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
                last_heartbeat_worker_version=?,
                last_heartbeat_service_state=?,
                last_heartbeat_timer_state=?,
                last_heartbeat_self_check=?
            WHERE host_id=? AND status='paired' AND last_heartbeat_sequence<?
            """,
            (
                occurred_at,
                datetime.fromtimestamp(observed_at, UTC).isoformat(),
                sequence,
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
        "worker_version": worker_version,
        "service_state": service_state,
        "timer_state": timer_state,
        "self_check": self_check,
        "status": "paired",
    }
