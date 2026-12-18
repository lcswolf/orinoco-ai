"""Admin API tests for canonical Discord staff tenant binding."""

from fastapi.testclient import TestClient

from orinoco.db import create_user, initialise_database
from orinoco.main import app


def _csrf(client: TestClient) -> str:
    return client.get("/api/auth/csrf").json()["csrf_token"]


def _sign_in(client: TestClient) -> None:
    response = client.post(
        "/api/auth/login",
        headers={"X-CSRF-Token": _csrf(client)},
        json={"username": "stafftenantadmin", "password": "a-long-admin-password-123"},
    )
    assert response.status_code == 200


def _payload(tenant_id: str) -> dict[str, object]:
    return {
        "discord_user_id": "123456789012345678",
        "tenant_id": tenant_id,
        "role": "staff",
        "scope": "selected",
        "resource_ids": ["server-123"],
        "capabilities": ["support.ask"],
        "reason": "Approved customer support staff access",
        "expires_at": None,
    }


def test_staff_grant_api_rejects_display_name_or_free_form_tenant_before_lookup(tmp_path, monkeypatch):
    database = tmp_path / "staff-tenant-invalid.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    initialise_database(database)
    create_user(
        "stafftenantadmin",
        "a-long-admin-password-123",
        role="admin",
        database_path=database,
    )

    async def unexpected_lookup(_account_id: str):
        raise AssertionError("Non-numeric tenant IDs must be rejected before Panel lookup")

    monkeypatch.setattr(
        "orinoco.hosting.application_api.get_application_user_identity",
        unexpected_lookup,
    )
    with TestClient(app, base_url="https://testserver") as client:
        _sign_in(client)
        response = client.post(
            "/api/admin/discord/staff-grants",
            headers={"X-CSRF-Token": _csrf(client)},
            json=_payload("customer-42"),
        )

    assert response.status_code == 422


def test_staff_grant_api_rejects_unknown_game_panel_customer_account(tmp_path, monkeypatch):
    database = tmp_path / "staff-tenant-unknown.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    initialise_database(database)
    create_user(
        "stafftenantadmin",
        "a-long-admin-password-123",
        role="admin",
        database_path=database,
    )
    lookups: list[str] = []

    async def missing_account(account_id: str):
        lookups.append(account_id)
        return None

    monkeypatch.setattr(
        "orinoco.hosting.application_api.get_application_user_identity",
        missing_account,
    )
    with TestClient(app, base_url="https://testserver") as client:
        _sign_in(client)
        response = client.post(
            "/api/admin/discord/staff-grants",
            headers={"X-CSRF-Token": _csrf(client)},
            json=_payload("987654321"),
        )

    assert response.status_code == 422
    assert "could not be verified" in response.json()["detail"]
    assert lookups == ["987654321"]


def test_staff_grant_api_rejects_servers_outside_verified_customer_inventory(tmp_path, monkeypatch):
    database = tmp_path / "staff-tenant-resource.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    initialise_database(database)
    create_user(
        "stafftenantadmin",
        "a-long-admin-password-123",
        role="admin",
        database_path=database,
    )
    lookups: list[str] = []

    async def verified_account(account_id: str):
        lookups.append("account:" + account_id)
        return {"id": account_id, "username": "verifiedcustomer"}

    async def current_servers(account_id: str):
        lookups.append("servers:" + account_id)
        return ["server-owned-by-this-customer"]

    monkeypatch.setattr(
        "orinoco.hosting.application_api.get_application_user_identity",
        verified_account,
    )
    monkeypatch.setattr(
        "orinoco.hosting.application_api.list_application_user_server_identifiers",
        current_servers,
    )
    with TestClient(app, base_url="https://testserver") as client:
        _sign_in(client)
        response = client.post(
            "/api/admin/discord/staff-grants",
            headers={"X-CSRF-Token": _csrf(client)},
            json=_payload("987654321"),
        )

    assert response.status_code == 422
    assert "do not belong" in response.json()["detail"]
    assert lookups == ["account:987654321", "servers:987654321"]
