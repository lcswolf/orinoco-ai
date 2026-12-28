from __future__ import annotations

import hashlib
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from orinoco.db import CURRENT_SCHEMA_VERSION, create_user, initialise_database
from orinoco.host_worker.store import (
    HostWorkerStoreError,
    complete_host_worker_enrolment,
    get_completed_host_worker_enrolment,
    create_host_record,
    get_host_worker_installation_id,
    issue_host_worker_pairing_token,
    list_host_worker_records,
    revoke_host_worker_record,
    validate_host_worker_enrolment_token,
)


def _accounts(database):
    initialise_database(database)
    admin = create_user(
        "hostworkeradmin", "a-long-admin-password-123", role="admin", database_path=database
    )
    owner = create_user(
        "hostworkerowner", "a-long-user-password-456", database_path=database
    )
    return admin, owner


def test_host_worker_schema_is_current_and_installation_id_is_stable(tmp_path):
    database = tmp_path / "orinoco.sqlite3"
    _accounts(database)

    first = get_host_worker_installation_id(database_path=database)
    second = get_host_worker_installation_id(database_path=database)

    assert first == second
    assert len(first) == 36
    with sqlite3.connect(database) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == CURRENT_SCHEMA_VERSION
        assert connection.execute(
            "SELECT COUNT(*) FROM host_worker_installation"
        ).fetchone()[0] == 1


def test_admin_can_create_pending_host_for_active_customer(tmp_path):
    database = tmp_path / "orinoco.sqlite3"
    admin, owner = _accounts(database)

    host = create_host_record(
        owner_user_id=owner.id,
        display_name="Game Node London",
        created_by_user_id=admin.id,
        database_path=database,
    )

    assert host["status"] == "pending_pairing"
    assert host["owner_user_id"] == owner.id
    assert host["display_name"] == "Game Node London"
    assert list_host_worker_records(
        requested_by_user_id=admin.id, database_path=database
    )[0]["host_id"] == host["host_id"]


def test_host_creation_rejects_non_admin_and_inactive_or_admin_owner(tmp_path):
    database = tmp_path / "orinoco.sqlite3"
    admin, owner = _accounts(database)

    with pytest.raises(PermissionError):
        create_host_record(
            owner_user_id=owner.id,
            display_name="Node",
            created_by_user_id=owner.id,
            database_path=database,
        )
    with pytest.raises(LookupError):
        create_host_record(
            owner_user_id=admin.id,
            display_name="Admin node",
            created_by_user_id=admin.id,
            database_path=database,
        )
    with pytest.raises(ValueError):
        create_host_record(
            owner_user_id=owner.id,
            display_name="Bad\nName",
            created_by_user_id=admin.id,
            database_path=database,
        )


def test_pairing_token_is_returned_once_and_only_hash_is_persisted(tmp_path):
    database = tmp_path / "orinoco.sqlite3"
    admin, owner = _accounts(database)
    host = create_host_record(
        owner_user_id=owner.id,
        display_name="Node A",
        created_by_user_id=admin.id,
        database_path=database,
    )

    issued = issue_host_worker_pairing_token(
        host_id=str(host["host_id"]),
        created_by_user_id=admin.id,
        ttl_seconds=300,
        database_path=database,
    )

    with sqlite3.connect(database) as connection:
        stored = connection.execute(
            "SELECT token_hash, installation_id, expires_at, consumed_at, revoked_at "
            "FROM host_worker_enrolments"
        ).fetchone()
    assert stored[0] == hashlib.sha256(str(issued["token"]).encode("ascii")).hexdigest()
    assert stored[0] != issued["token"]
    assert stored[1] == issued["installation_id"]
    assert stored[2] == issued["expires_at"]
    assert stored[3:] == (None, None)
    assert "token" not in list_host_worker_records(
        requested_by_user_id=admin.id, database_path=database
    )[0]


def test_reissuing_pairing_token_revokes_previous_token(tmp_path):
    database = tmp_path / "orinoco.sqlite3"
    admin, owner = _accounts(database)
    host = create_host_record(
        owner_user_id=owner.id,
        display_name="Node B",
        created_by_user_id=admin.id,
        database_path=database,
    )

    first = issue_host_worker_pairing_token(
        host_id=str(host["host_id"]), created_by_user_id=admin.id,
        database_path=database,
    )
    second = issue_host_worker_pairing_token(
        host_id=str(host["host_id"]), created_by_user_id=admin.id,
        database_path=database,
    )

    with sqlite3.connect(database) as connection:
        rows = connection.execute(
            "SELECT token_hash, revoked_at FROM host_worker_enrolments ORDER BY created_at, token_hash"
        ).fetchall()
    first_hash = hashlib.sha256(str(first["token"]).encode("ascii")).hexdigest()
    second_hash = hashlib.sha256(str(second["token"]).encode("ascii")).hexdigest()
    by_hash = {row[0]: row[1] for row in rows}
    assert by_hash[first_hash] is not None
    assert by_hash[second_hash] is None


def test_revoking_host_invalidates_outstanding_tokens_and_is_idempotent(tmp_path):
    database = tmp_path / "orinoco.sqlite3"
    admin, owner = _accounts(database)
    host = create_host_record(
        owner_user_id=owner.id,
        display_name="Node C",
        created_by_user_id=admin.id,
        database_path=database,
    )
    issued = issue_host_worker_pairing_token(
        host_id=str(host["host_id"]), created_by_user_id=admin.id,
        database_path=database,
    )

    assert revoke_host_worker_record(
        host_id=str(host["host_id"]), revoked_by_user_id=admin.id,
        database_path=database,
    )
    assert not revoke_host_worker_record(
        host_id=str(host["host_id"]), revoked_by_user_id=admin.id,
        database_path=database,
    )
    with sqlite3.connect(database) as connection:
        state = connection.execute(
            "SELECT status FROM host_worker_hosts WHERE host_id=?", (host["host_id"],)
        ).fetchone()[0]
        token_state = connection.execute(
            "SELECT revoked_at FROM host_worker_enrolments WHERE token_hash=?",
            (hashlib.sha256(str(issued["token"]).encode("ascii")).hexdigest(),),
        ).fetchone()[0]
    assert state == "revoked"
    assert token_state is not None
    with pytest.raises(HostWorkerStoreError):
        issue_host_worker_pairing_token(
            host_id=str(host["host_id"]), created_by_user_id=admin.id,
            database_path=database,
        )


def test_host_worker_events_are_append_only(tmp_path):
    database = tmp_path / "orinoco.sqlite3"
    admin, owner = _accounts(database)
    host = create_host_record(
        owner_user_id=owner.id,
        display_name="Node D",
        created_by_user_id=admin.id,
        database_path=database,
    )

    with sqlite3.connect(database) as connection:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute(
                "UPDATE host_worker_events SET reason_code='tampered' WHERE host_id=?",
                (host["host_id"],),
            )
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute(
                "DELETE FROM host_worker_events WHERE host_id=?",
                (host["host_id"],),
            )



def test_host_worker_pairing_token_lifetime_is_bounded(tmp_path):
    database = tmp_path / "orinoco.sqlite3"
    admin, owner = _accounts(database)
    host = create_host_record(
        owner_user_id=owner.id,
        display_name="Node E",
        created_by_user_id=admin.id,
        database_path=database,
    )
    for ttl in (59, 601, True, "300"):
        with pytest.raises(ValueError):
            issue_host_worker_pairing_token(
                host_id=str(host["host_id"]),
                created_by_user_id=admin.id,
                ttl_seconds=ttl,
                database_path=database,
            )


def test_host_worker_store_requires_active_admin_for_listing(tmp_path):
    database = tmp_path / "orinoco.sqlite3"
    admin, owner = _accounts(database)
    with sqlite3.connect(database) as connection:
        connection.execute("UPDATE users SET active=0 WHERE id=?", (admin.id,))

    with pytest.raises(PermissionError):
        list_host_worker_records(
            requested_by_user_id=admin.id,
            database_path=database,
        )
    with pytest.raises(PermissionError):
        create_host_record(
            owner_user_id=owner.id,
            display_name="Node F",
            created_by_user_id=admin.id,
            database_path=database,
        )


def test_schema_v31_upgrade_adds_host_worker_control_plane_tables(tmp_path):
    database = tmp_path / "schema-v31-host-worker.sqlite3"
    admin, owner = _accounts(database)
    # Simulate a database from the previous released schema.
    with sqlite3.connect(database) as connection:
        connection.execute("DROP TRIGGER IF EXISTS host_worker_events_no_update")
        connection.execute("DROP TRIGGER IF EXISTS host_worker_events_no_delete")
        connection.execute("DROP TABLE host_worker_events")
        connection.execute("DROP TABLE IF EXISTS host_worker_certificates")
        connection.execute("DROP TABLE host_worker_enrolments")
        connection.execute("DROP TABLE host_worker_hosts")
        connection.execute("DROP TABLE host_worker_installation")
        connection.execute("PRAGMA user_version=31")

    initialise_database(database)
    host = create_host_record(
        owner_user_id=owner.id,
        display_name="Upgrade test node",
        created_by_user_id=admin.id,
        database_path=database,
    )
    with sqlite3.connect(database) as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        tables = {
            row[0] for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        triggers = {
            row[0] for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='trigger'"
            )
        }
    assert version == CURRENT_SCHEMA_VERSION
    assert {
        "host_worker_installation",
        "host_worker_hosts",
        "host_worker_enrolments",
        "host_worker_events",
        "host_worker_certificates",
    } <= tables
    assert {
        "host_worker_events_no_update",
        "host_worker_events_no_delete",
    } <= triggers
    assert host["status"] == "pending_pairing"



def _complete_pairing(database, host, issued, *, worker_id="a" * 32, serial="123456"):
    now = int(time.time())
    return complete_host_worker_enrolment(
        token=str(issued["token"]),
        worker_id=worker_id,
        serial_number=serial,
        fingerprint_sha256="b" * 64,
        ca_fingerprint_sha256="c" * 64,
        csr_sha256="d" * 64,
        certificate_pem="-----BEGIN CERTIFICATE-----\nZm9v\n-----END CERTIFICATE-----\n",
        ca_certificate_pem="-----BEGIN CERTIFICATE-----\nYmFy\n-----END CERTIFICATE-----\n",
        issued_at=now - 120,
        expires_at=now + 30 * 86400,
        database_path=database,
    )


def test_enrolment_token_validation_binds_pending_host_and_installation(tmp_path):
    database = tmp_path / "enrolment-validate.sqlite3"
    admin, owner = _accounts(database)
    host = create_host_record(
        owner_user_id=owner.id, display_name="Pairing node",
        created_by_user_id=admin.id, database_path=database,
    )
    issued = issue_host_worker_pairing_token(
        host_id=str(host["host_id"]), created_by_user_id=admin.id,
        ttl_seconds=300, database_path=database,
    )
    binding = validate_host_worker_enrolment_token(str(issued["token"]), database_path=database)
    assert binding["host_id"] == host["host_id"]
    assert binding["installation_id"] == issued["installation_id"]
    assert binding["expires_at"] == issued["expires_at"]


def test_enrolment_completion_consumes_token_and_persists_certificate_atomically(tmp_path):
    database = tmp_path / "enrolment-complete.sqlite3"
    admin, owner = _accounts(database)
    host = create_host_record(
        owner_user_id=owner.id, display_name="Pairing node",
        created_by_user_id=admin.id, database_path=database,
    )
    issued = issue_host_worker_pairing_token(
        host_id=str(host["host_id"]), created_by_user_id=admin.id,
        ttl_seconds=300, database_path=database,
    )
    result = _complete_pairing(database, host, issued)
    assert result["status"] == "paired"
    assert result["worker_id"] == "a" * 32
    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        host_row = connection.execute(
            "SELECT status, worker_id, paired_at FROM host_worker_hosts WHERE host_id=?",
            (host["host_id"],),
        ).fetchone()
        token_row = connection.execute(
            "SELECT consumed_at FROM host_worker_enrolments WHERE token_hash=?",
            (hashlib.sha256(str(issued["token"]).encode("ascii")).hexdigest(),),
        ).fetchone()
        certificate = connection.execute(
            "SELECT host_id, worker_id, fingerprint_sha256, ca_fingerprint_sha256, revoked_at "
            "FROM host_worker_certificates WHERE serial_number='123456'"
        ).fetchone()
        events = connection.execute(
            "SELECT event_type FROM host_worker_events WHERE host_id=? ORDER BY event_id",
            (host["host_id"],),
        ).fetchall()
    assert host_row["status"] == "paired"
    assert host_row["worker_id"] == "a" * 32
    assert host_row["paired_at"]
    assert token_row["consumed_at"] is not None
    assert certificate["host_id"] == host["host_id"]
    assert certificate["worker_id"] == "a" * 32
    assert certificate["fingerprint_sha256"] == "b" * 64
    assert certificate["ca_fingerprint_sha256"] == "c" * 64
    assert certificate["revoked_at"] is None
    assert {row["event_type"] for row in events} >= {"worker_paired", "certificate_issued"}
    with pytest.raises(HostWorkerStoreError):
        validate_host_worker_enrolment_token(str(issued["token"]), database_path=database)
    with pytest.raises(HostWorkerStoreError):
        _complete_pairing(database, host, issued, serial="123457")


def test_enrolment_token_can_only_be_completed_once_under_concurrency(tmp_path):
    database = tmp_path / "enrolment-race.sqlite3"
    admin, owner = _accounts(database)
    host = create_host_record(
        owner_user_id=owner.id, display_name="Concurrent node",
        created_by_user_id=admin.id, database_path=database,
    )
    issued = issue_host_worker_pairing_token(
        host_id=str(host["host_id"]), created_by_user_id=admin.id,
        ttl_seconds=300, database_path=database,
    )

    def attempt(index):
        try:
            return _complete_pairing(
                database, host, issued,
                worker_id=f"{index:032x}", serial=str(100000 + index),
            )
        except HostWorkerStoreError:
            return None

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(attempt, range(16)))
    assert sum(result is not None for result in results) == 1
    with sqlite3.connect(database) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM host_worker_certificates WHERE host_id=?",
            (host["host_id"],),
        ).fetchone()[0] == 1


def test_host_revocation_revokes_issued_worker_certificates(tmp_path):
    database = tmp_path / "certificate-revoke.sqlite3"
    admin, owner = _accounts(database)
    host = create_host_record(
        owner_user_id=owner.id, display_name="Revocation node",
        created_by_user_id=admin.id, database_path=database,
    )
    issued = issue_host_worker_pairing_token(
        host_id=str(host["host_id"]), created_by_user_id=admin.id,
        ttl_seconds=300, database_path=database,
    )
    _complete_pairing(database, host, issued)
    assert revoke_host_worker_record(
        host_id=str(host["host_id"]), revoked_by_user_id=admin.id,
        database_path=database,
    )
    with sqlite3.connect(database) as connection:
        revoked_at = connection.execute(
            "SELECT revoked_at FROM host_worker_certificates WHERE serial_number='123456'"
        ).fetchone()[0]
        events = {
            row[0] for row in connection.execute(
                "SELECT event_type FROM host_worker_events WHERE host_id=?",
                (host["host_id"],),
            )
        }
    assert revoked_at is not None
    assert "certificate_revoked" in events
    assert get_completed_host_worker_enrolment(
        token=str(issued["token"]),
        worker_id="a" * 32,
        csr_sha256="d" * 64,
        database_path=database,
    ) is None


def test_enrolment_rejects_expired_token_and_invalid_certificate_metadata(tmp_path):
    database = tmp_path / "enrolment-invalid.sqlite3"
    admin, owner = _accounts(database)
    host = create_host_record(
        owner_user_id=owner.id, display_name="Expired node",
        created_by_user_id=admin.id, database_path=database,
    )
    issued = issue_host_worker_pairing_token(
        host_id=str(host["host_id"]), created_by_user_id=admin.id,
        ttl_seconds=300, database_path=database,
    )
    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE host_worker_enrolments SET expires_at=? WHERE token_hash=?",
            (int(time.time()) - 1, hashlib.sha256(str(issued["token"]).encode("ascii")).hexdigest()),
        )
    with pytest.raises(HostWorkerStoreError):
        validate_host_worker_enrolment_token(str(issued["token"]), database_path=database)
    with pytest.raises(ValueError):
        complete_host_worker_enrolment(
            token=str(issued["token"]), worker_id="invalid", serial_number="1",
            fingerprint_sha256="b" * 64, ca_fingerprint_sha256="c" * 64,
            csr_sha256="d" * 64,
            certificate_pem="-----BEGIN CERTIFICATE-----\nZm9v\n-----END CERTIFICATE-----\n",
            ca_certificate_pem="-----BEGIN CERTIFICATE-----\nYmFy\n-----END CERTIFICATE-----\n",
            issued_at=int(time.time()) - 1, expires_at=int(time.time()) + 100,
            database_path=database,
        )



def test_schema_v32_upgrade_adds_host_worker_certificate_registry(tmp_path):
    database = tmp_path / "schema-v32-host-worker.sqlite3"
    _accounts(database)
    with sqlite3.connect(database) as connection:
        connection.execute("DROP TABLE IF EXISTS host_worker_certificates")
        connection.execute("PRAGMA user_version=32")
    initialise_database(database)
    with sqlite3.connect(database) as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        columns = {
            row[1] for row in connection.execute("PRAGMA table_info(host_worker_certificates)")
        }
    assert version == CURRENT_SCHEMA_VERSION
    assert {
        "serial_number", "host_id", "worker_id", "fingerprint_sha256",
        "ca_fingerprint_sha256", "issued_at", "expires_at", "revoked_at",
        "created_by_user_id",
    } <= columns



def test_repeated_host_revocation_repairs_unrevoked_certificate_records(tmp_path):
    database = tmp_path / "certificate-repair.sqlite3"
    admin, owner = _accounts(database)
    host = create_host_record(
        owner_user_id=owner.id, display_name="Legacy revoked node",
        created_by_user_id=admin.id, database_path=database,
    )
    issued = issue_host_worker_pairing_token(
        host_id=str(host["host_id"]), created_by_user_id=admin.id,
        ttl_seconds=300, database_path=database,
    )
    _complete_pairing(database, host, issued)
    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE host_worker_hosts SET status='revoked' WHERE host_id=?",
            (host["host_id"],),
        )
    assert revoke_host_worker_record(
        host_id=str(host["host_id"]), revoked_by_user_id=admin.id,
        database_path=database,
    )
    with sqlite3.connect(database) as connection:
        revoked_at = connection.execute(
            "SELECT revoked_at FROM host_worker_certificates WHERE serial_number='123456'"
        ).fetchone()[0]
    assert revoked_at is not None
    assert not revoke_host_worker_record(
        host_id=str(host["host_id"]), revoked_by_user_id=admin.id,
        database_path=database,
    )



def test_schema_v33_upgrade_adds_idempotent_certificate_delivery_columns(tmp_path):
    database = tmp_path / "schema-v33-host-worker.sqlite3"
    _accounts(database)
    with sqlite3.connect(database) as connection:
        connection.execute("DROP TABLE host_worker_certificates")
        connection.execute(
            """
            CREATE TABLE host_worker_certificates (
                serial_number TEXT PRIMARY KEY,
                host_id TEXT NOT NULL REFERENCES host_worker_hosts(host_id),
                worker_id TEXT NOT NULL,
                fingerprint_sha256 TEXT NOT NULL UNIQUE,
                ca_fingerprint_sha256 TEXT NOT NULL,
                issued_at INTEGER NOT NULL,
                expires_at INTEGER NOT NULL,
                revoked_at INTEGER,
                created_by_user_id INTEGER REFERENCES users(id)
            )
            """
        )
        connection.execute("PRAGMA user_version=33")
    initialise_database(database)
    with sqlite3.connect(database) as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        columns = {
            row[1] for row in connection.execute("PRAGMA table_info(host_worker_certificates)")
        }
    assert version == CURRENT_SCHEMA_VERSION
    assert {"csr_sha256", "certificate_pem", "ca_certificate_pem"} <= columns



def test_completed_enrolment_returns_same_public_certificate_for_idempotent_retry(tmp_path):
    database = tmp_path / "enrolment-retry.sqlite3"
    admin, owner = _accounts(database)
    host = create_host_record(
        owner_user_id=owner.id, display_name="Retry node",
        created_by_user_id=admin.id, database_path=database,
    )
    issued = issue_host_worker_pairing_token(
        host_id=str(host["host_id"]), created_by_user_id=admin.id,
        ttl_seconds=300, database_path=database,
    )
    _complete_pairing(database, host, issued)
    result = get_completed_host_worker_enrolment(
        token=str(issued["token"]),
        worker_id="a" * 32,
        csr_sha256="d" * 64,
        database_path=database,
    )
    assert result is not None
    assert result["host_id"] == host["host_id"]
    assert result["serial_number"] == "123456"
    assert "BEGIN CERTIFICATE" in result["certificate_pem"]
    assert "PRIVATE KEY" not in result["certificate_pem"]
    assert get_completed_host_worker_enrolment(
        token=str(issued["token"]),
        worker_id="a" * 32,
        csr_sha256="e" * 64,
        database_path=database,
    ) is None



def test_schema_v34_upgrade_adds_heartbeat_replay_and_health_fields(tmp_path):
    database = tmp_path / "schema-v34-host-worker-heartbeat.sqlite3"
    _accounts(database)
    with sqlite3.connect(database) as connection:
        connection.execute("DROP TABLE IF EXISTS host_worker_heartbeat_replays")
        for column in (
            "last_worker_version",
            "last_service_state",
            "last_timer_state",
            "last_self_check",
        ):
            connection.execute(f"ALTER TABLE host_worker_hosts DROP COLUMN {column}")
        connection.execute("PRAGMA user_version=34")

    initialise_database(database)
    with sqlite3.connect(database) as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        replay_table = connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='host_worker_heartbeat_replays'"
        ).fetchone()
        host_columns = {
            row[1] for row in connection.execute("PRAGMA table_info(host_worker_hosts)")
        }
    assert version == CURRENT_SCHEMA_VERSION == 35
    assert replay_table is not None
    assert {
        "last_worker_version",
        "last_service_state",
        "last_timer_state",
        "last_self_check",
    } <= host_columns
