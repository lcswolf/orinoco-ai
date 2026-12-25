from __future__ import annotations

import hashlib
import sqlite3

import pytest

from orinoco.db import CURRENT_SCHEMA_VERSION, create_user, initialise_database
from orinoco.host_worker.store import (
    HostWorkerStoreError,
    create_host_record,
    get_host_worker_installation_id,
    issue_host_worker_pairing_token,
    list_host_worker_records,
    revoke_host_worker_record,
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
    } <= tables
    assert {
        "host_worker_events_no_update",
        "host_worker_events_no_delete",
    } <= triggers
    assert host["status"] == "pending_pairing"
