"""Admin tests for the read-only WHMCS catalogue refresh."""

from fastapi.testclient import TestClient

from orinoco.admin import routes as admin_routes
from orinoco.db import create_user, initialise_database
from orinoco.main import app
from orinoco.runtime_settings import reset_runtime_settings


def _csrf(client: TestClient) -> str:
    return client.get("/api/auth/csrf").json()["csrf_token"]


def _sign_in(client: TestClient, username: str, password: str) -> None:
    response = client.post(
        "/api/auth/login",
        headers={"X-CSRF-Token": _csrf(client)},
        json={"username": username, "password": password},
    )
    assert response.status_code == 200


def test_admin_whmcs_test_refreshes_shared_catalogue_cache_without_exposing_secrets(tmp_path, monkeypatch):
    database = tmp_path / "whmcs-admin.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    monkeypatch.setenv("ORINOCO_WHMCS_URL", "https://billing.example.org")
    initialise_database(database)
    create_user(
        "whmcsadmin",
        "a-long-admin-password-123",
        role="admin",
        database_path=database,
    )
    reset_runtime_settings()
    calls = []

    def secret(name):
        calls.append(name)
        return {
            "whmcs_api_identifier": "private-api-id",
            "whmcs_api_secret": "private-api-secret",
        }[name]

    async def fetch(identifier, api_secret):
        assert identifier == "private-api-id"
        assert api_secret == "private-api-secret"
        return [{"product_id": 12, "name": "Minecraft Hosting"}]

    def store(base_url, products, *, database_path):
        assert base_url == "https://billing.example.org"
        assert products == [{"product_id": 12, "name": "Minecraft Hosting"}]
        assert database_path == database
        return {"fetched_at": "2026-12-04T12:00:00+00:00", "product_count": 1}

    monkeypatch.setattr("orinoco.operator_credentials.get_operator_secret", secret)
    monkeypatch.setattr("orinoco.business.whmcs.fetch_whmcs_catalogue", fetch)
    monkeypatch.setattr("orinoco.business.cache.store_business_catalogue", store)
    try:
        with TestClient(app, base_url="https://testserver") as client:
            _sign_in(client, "whmcsadmin", "a-long-admin-password-123")
            response = client.post(
                "/api/admin/business/whmcs/test",
                headers={"X-CSRF-Token": _csrf(client)},
            )
        assert response.status_code == 200
        payload = response.json()
        assert payload["connected"] is True
        assert payload["product_count"] == 1
        assert payload["catalogue_cached_at"] == "2026-12-04T12:00:00+00:00"
        assert "private-api-id" not in response.text
        assert "private-api-secret" not in response.text
        assert calls == ["whmcs_api_identifier", "whmcs_api_secret"]
    finally:
        reset_runtime_settings()


def test_whmcs_catalogue_status_is_admin_only_and_contains_no_product_data(tmp_path, monkeypatch):
    database = tmp_path / "whmcs-status.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    monkeypatch.setenv("ORINOCO_WHMCS_URL", "https://billing.example.org")
    initialise_database(database)
    create_user(
        "whmcsadmin",
        "a-long-admin-password-456",
        role="admin",
        database_path=database,
    )
    create_user("whmcsuser", "a-long-user-password-456", database_path=database)
    reset_runtime_settings()
    monkeypatch.setattr(
        "orinoco.business.cache.get_business_catalogue_status",
        lambda *_args, **_kwargs: {
            "configured": True,
            "fetched_at": "2026-12-04T12:00:00+00:00",
            "product_count": 3,
        },
    )
    try:
        with TestClient(app, base_url="https://testserver") as client:
            anonymous = client.get("/api/admin/business/whmcs/status")
            _sign_in(client, "whmcsuser", "a-long-user-password-456")
            ordinary = client.get("/api/admin/business/whmcs/status")
            client.post("/api/auth/logout", headers={"X-CSRF-Token": _csrf(client)})
            _sign_in(client, "whmcsadmin", "a-long-admin-password-456")
            admin = client.get("/api/admin/business/whmcs/status")
        assert anonymous.status_code in {401, 403}
        assert ordinary.status_code == 403
        assert admin.status_code == 200
        assert admin.json() == {
            "configured": True,
            "fetched_at": "2026-12-04T12:00:00+00:00",
            "product_count": 3,
        }
    finally:
        reset_runtime_settings()
