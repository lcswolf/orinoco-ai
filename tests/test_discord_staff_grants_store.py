"""Persistence and audit tests for Discord community staff grants."""

import sqlite3
from datetime import UTC, datetime, timedelta

import pytest

from orinoco.db import (
    create_discord_staff_grant,
    create_first_admin,
    initialise_database,
    list_discord_staff_grants,
    list_discord_staff_grant_events,
    revoke_discord_staff_grant,
)


def _admin(tmp_path):
    database = tmp_path / "orinoco.sqlite3"
    admin = create_first_admin(
        "grantadmin", "a-long-test-password-123", database_path=database
    )
    return database, admin


def _create(database, admin, **overrides):
    values = {
        "discord_user_id": "123456789012345678",
        "tenant_id": "42",
        "scope": "selected",
        "resource_ids": ["server-a", "server-b"],
        "capabilities": ["support.ask", "server.status"],
        "granted_by_admin_user_id": admin.id,
        "reason": "Approved by the installation owner.",
        "database_path": database,
    }
    values.update(overrides)
    return create_discord_staff_grant(**values)


def test_schema_migration_creates_grant_and_audit_tables(tmp_path):
    database = tmp_path / "orinoco.sqlite3"
    initialise_database(database)
    with sqlite3.connect(database) as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        tables = {
            row[0] for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
    assert version == 31
    assert "discord_staff_grants" in tables
    assert "discord_staff_grant_events" in tables


def test_admin_can_create_list_and_revoke_grant_with_audit(tmp_path):
    database, admin = _admin(tmp_path)
    grant = _create(database, admin)

    assert grant["discord_user_id"] == "123456789012345678"
    assert grant["tenant_id"] == "42"
    assert grant["role"] == "staff"
    assert grant["resource_ids"] == ["server-a", "server-b"]
    assert len(list_discord_staff_grants(database_path=database)) == 1

    assert revoke_discord_staff_grant(
        str(grant["grant_id"]),
        revoked_by_admin_user_id=admin.id,
        reason="Staff access no longer required.",
        database_path=database,
    )
    assert list_discord_staff_grants(
        include_revoked=False, database_path=database
    ) == []
    all_grants = list_discord_staff_grants(database_path=database)
    assert all_grants[0]["revoked_at"] is not None

    with sqlite3.connect(database) as connection:
        events = connection.execute(
            "SELECT event_type FROM discord_staff_grant_events "
            "WHERE grant_id = ? ORDER BY event_id",
            (grant["grant_id"],),
        ).fetchall()
    assert [row[0] for row in events] == ["created", "revoked"]
    audit = list_discord_staff_grant_events(str(grant["grant_id"]), database_path=database)
    assert [item["event_type"] for item in audit] == ["created", "revoked"]
    assert all("token" not in item and "secret" not in item for item in audit)


def test_all_scope_has_no_resource_allowlist_and_selected_scope_requires_one(tmp_path):
    database, admin = _admin(tmp_path)
    grant = _create(database, admin, scope="all", resource_ids=[])
    assert grant["scope"] == "all"
    with pytest.raises(ValueError, match="must not carry"):
        _create(database, admin, scope="all", resource_ids=["server-a"])
    with pytest.raises(ValueError, match="require at least one"):
        _create(database, admin, scope="selected", resource_ids=[])


def test_tenant_and_exact_server_ids_are_validated(tmp_path):
    database, admin = _admin(tmp_path)
    with pytest.raises(ValueError, match="tenant"):
        _create(database, admin, tenant_id="../other")
    with pytest.raises(ValueError, match="numeric Game Panel"):
        _create(database, admin, tenant_id="customer-42")
    with pytest.raises(ValueError, match="resource"):
        _create(database, admin, resource_ids=["server/a"])


def test_expiry_must_be_timezone_aware_and_within_one_year(tmp_path):
    database, admin = _admin(tmp_path)
    with pytest.raises(ValueError, match="timezone"):
        _create(database, admin, expires_at=datetime(2026, 12, 20))
    with pytest.raises(ValueError, match="365 days"):
        _create(database, admin, expires_at=datetime.now(UTC) + timedelta(days=366))


def test_only_active_admin_can_grant_or_revoke(tmp_path):
    database, admin = _admin(tmp_path)
    with sqlite3.connect(database) as connection:
        connection.execute(
            "INSERT INTO users(username,password_hash,role,active,created_at) "
            "VALUES('ordinaryuser','unused-hash','user',1,'2026-12-18T00:00:00+00:00')"
        )
        user_id = connection.execute(
            "SELECT id FROM users WHERE username='ordinaryuser'"
        ).fetchone()[0]
    with pytest.raises(ValueError, match="Only an active"):
        _create(database, admin, granted_by_admin_user_id=user_id)
    grant = _create(database, admin)
    with pytest.raises(ValueError, match="Only an active"):
        revoke_discord_staff_grant(
            str(grant["grant_id"]),
            revoked_by_admin_user_id=user_id,
            reason="Not authorised.",
            database_path=database,
        )


def test_duplicate_revocation_is_idempotent_and_wrong_tenant_filter_is_empty(tmp_path):
    database, admin = _admin(tmp_path)
    grant = _create(database, admin)
    _create(database, admin, discord_user_id="999999999999999999")
    assert list_discord_staff_grants(
        tenant_id="999", database_path=database
    ) == []
    assert [item["discord_user_id"] for item in list_discord_staff_grants(
        discord_user_id="123456789012345678", include_revoked=False,
        database_path=database,
    )] == ["123456789012345678"]
    assert revoke_discord_staff_grant(
        str(grant["grant_id"]),
        revoked_by_admin_user_id=admin.id,
        reason="Revoke.",
        database_path=database,
    )
    assert not revoke_discord_staff_grant(
        str(grant["grant_id"]),
        revoked_by_admin_user_id=admin.id,
        reason="Repeat revoke.",
        database_path=database,
    )



def test_store_rejects_delegated_scope_until_grantor_authority_is_enforced(tmp_path):
    database, admin = _admin(tmp_path)
    with pytest.raises(ValueError, match="Delegated grants are unavailable"):
        _create(database, admin, scope="delegated", resource_ids=["server-a"])
