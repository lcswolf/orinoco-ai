"""Admin API tests for Discord staff-grant management."""

from fastapi.testclient import TestClient

from orinoco.db import (
    create_user,
    initialise_database,
    record_discord_staff_access_event,
)
from orinoco.main import app


def _csrf(client):
    return client.get("/api/auth/csrf").json()["csrf_token"]


def _sign_in(client, username, password):
    response = client.post(
        "/api/auth/login",
        headers={"X-CSRF-Token": _csrf(client)},
        json={"username": username, "password": password},
    )
    assert response.status_code == 200


def test_admin_can_create_list_and_revoke_discord_staff_grant(tmp_path, monkeypatch):
    database = tmp_path / "discord-staff.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    initialise_database(database)
    create_user(
        "staffadmin", "a-long-admin-password-123",
        role="admin", database_path=database,
    )

    async def verified_account(account_id: str):
        assert account_id == "42"
        return {"id": account_id, "username": "verifiedcustomer"}

    async def current_servers(account_id: str):
        assert account_id == "42"
        return ["server-a", "server-b"]

    monkeypatch.setattr("orinoco.hosting.application_api.get_application_user_identity", verified_account)
    monkeypatch.setattr("orinoco.hosting.application_api.list_application_user_server_identifiers", current_servers)
    with TestClient(app, base_url="https://testserver") as client:
        _sign_in(client, "staffadmin", "a-long-admin-password-123")
        created = client.post(
            "/api/admin/discord/staff-grants",
            headers={"X-CSRF-Token": _csrf(client)},
            json={
                "discord_user_id": "123456789012345678",
                "tenant_id": "42",
                "role": "staff",
                "scope": "selected",
                "resource_ids": ["server-a", "server-b"],
                "capabilities": ["support.ask", "server.status"],
                "reason": "Approved support staff.",
                "expires_at": "2027-01-18T20:00:00+00:00",
            },
        )
        assert created.status_code == 201
        grant = created.json()["grant"]
        assert grant["discord_user_id"] == "123456789012345678"
        assert grant["tenant_id"] == "42"
        assert grant["role"] == "staff"
        assert grant["resource_ids"] == ["server-a", "server-b"]

        listed = client.get("/api/admin/discord/staff-grants?include_revoked=false")
        assert listed.status_code == 200
        assert len(listed.json()["grants"]) == 1

        revoked = client.request(
            "DELETE",
            f"/api/admin/discord/staff-grants/{grant['grant_id']}",
            headers={"X-CSRF-Token": _csrf(client)},
            json={"reason": "Access no longer required."},
        )
        assert revoked.status_code == 200
        assert revoked.json() == {"revoked": True}

        active = client.get("/api/admin/discord/staff-grants?include_revoked=false")
        all_grants = client.get("/api/admin/discord/staff-grants")
        assert active.json()["grants"] == []
        assert all_grants.json()["grants"][0]["revoked_at"] is not None
        audit = client.get(f"/api/admin/discord/staff-grants/{grant['grant_id']}/events")
        assert audit.status_code == 200
        assert [item["event_type"] for item in audit.json()["events"]] == ["created", "revoked"]

        record_discord_staff_access_event(
            discord_user_id="123456789012345678",
            guild_id="987654321098765432",
            command_name="staff_servers",
            capability="server.discovery",
            tenant_id="42",
            server_identifier="server-a",
            outcome="allowed",
            reason_code="live_grant_and_owner_match",
            database_path=database,
        )
        access_audit = client.get(
            "/api/admin/discord/staff-access-events?discord_user_id=123456789012345678"
        )
        assert access_audit.status_code == 200
        assert access_audit.json()["events"][0]["guild_id"] == "987654321098765432"
        assert access_audit.json()["events"][0]["server_identifier"] == "server-a"


def test_discord_staff_grant_api_requires_admin_and_csrf(tmp_path, monkeypatch):
    database = tmp_path / "discord-staff.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    initialise_database(database)
    create_user(
        "ordinaryuser", "a-long-user-password-456",
        database_path=database,
    )

    with TestClient(app, base_url="https://testserver") as client:
        anonymous = client.get("/api/admin/discord/staff-grants")
        _sign_in(client, "ordinaryuser", "a-long-user-password-456")
        ordinary = client.get("/api/admin/discord/staff-grants")
        ordinary_access_audit = client.get("/api/admin/discord/staff-access-events")
        no_csrf = client.post(
            "/api/admin/discord/staff-grants",
            json={
                "discord_user_id": "123456789012345678",
                "tenant_id": "42",
                "scope": "all",
                "capabilities": ["support.ask"],
                "reason": "No auth.",
            },
        )

    assert anonymous.status_code in {401, 403}
    assert ordinary.status_code == 403
    assert ordinary_access_audit.status_code == 403
    assert no_csrf.status_code == 403


def test_discord_staff_grant_api_rejects_invalid_scope_atomically(tmp_path, monkeypatch):
    database = tmp_path / "discord-staff.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    initialise_database(database)
    create_user(
        "staffadmin", "a-long-admin-password-123",
        role="admin", database_path=database,
    )

    async def verified_account(account_id: str):
        return {"id": account_id, "username": "verifiedcustomer"}

    monkeypatch.setattr("orinoco.hosting.application_api.get_application_user_identity", verified_account)
    with TestClient(app, base_url="https://testserver") as client:
        _sign_in(client, "staffadmin", "a-long-admin-password-123")
        response = client.post(
            "/api/admin/discord/staff-grants",
            headers={"X-CSRF-Token": _csrf(client)},
            json={
                "discord_user_id": "123456789012345678",
                "tenant_id": "42",
                "scope": "all",
                "resource_ids": ["server-a"],
                "capabilities": ["support.ask"],
                "reason": "Invalid all scope.",
            },
        )
        listed = client.get("/api/admin/discord/staff-grants")

    assert response.status_code == 422
    assert listed.json()["grants"] == []


def test_staff_access_audit_admin_ui_formats_unix_seconds(tmp_path, monkeypatch):
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(tmp_path / "staff-audit-ui.sqlite3"))
    with TestClient(app, base_url="https://testserver") as client:
        script = client.get("/static/app.js")
    assert script.status_code == 200
    assert "new Date(Number(event.occurred_at) * 1000).toLocaleString()" in script.text



def test_discord_staff_grant_api_rejects_delegated_scope_until_authority_is_enforced(tmp_path, monkeypatch):
    database = tmp_path / "discord-staff.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    initialise_database(database)
    create_user(
        "staffadmin", "a-long-admin-password-123",
        role="admin", database_path=database,
    )

    async def unexpected_panel_lookup(account_id: str):
        raise AssertionError("delegated scope must be rejected before provider lookup")

    monkeypatch.setattr(
        "orinoco.hosting.application_api.get_application_user_identity",
        unexpected_panel_lookup,
    )
    with TestClient(app, base_url="https://testserver") as client:
        _sign_in(client, "staffadmin", "a-long-admin-password-123")
        response = client.post(
            "/api/admin/discord/staff-grants",
            headers={"X-CSRF-Token": _csrf(client)},
            json={
                "discord_user_id": "123456789012345678",
                "tenant_id": "42",
                "role": "staff",
                "scope": "delegated",
                "resource_ids": ["server-a"],
                "capabilities": ["support.ask"],
                "reason": "Delegation must remain disabled.",
            },
        )
        listed = client.get("/api/admin/discord/staff-grants")

    assert response.status_code == 422
    assert "grantor-authority enforcement" in response.json()["detail"]
    assert listed.status_code == 200
    assert listed.json()["grants"] == []
