"""Tests for the administrator-owned application settings API."""

from fastapi.testclient import TestClient

from orinoco.db import create_user, initialise_database
from orinoco.main import app


def _csrf(client: TestClient) -> str:
    return client.get("/api/auth/csrf").json()["csrf_token"]


def _login(client: TestClient) -> None:
    token = _csrf(client)
    response = client.post(
        "/api/auth/login",
        headers={"X-CSRF-Token": token},
        json={"username": "settingsadmin", "password": "a-long-admin-password-123"},
    )
    assert response.status_code == 200


def test_admin_can_read_and_save_typed_settings(tmp_path, monkeypatch) -> None:
    database = tmp_path / "orinoco.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    monkeypatch.setenv("MODEL_CONTEXT", "4096")
    initialise_database(database)
    create_user(
        "settingsadmin",
        "a-long-admin-password-123",
        role="admin",
        database_path=database,
    )

    with TestClient(app, base_url="https://testserver") as client:
        assert client.get("/api/admin/settings").status_code == 401
        _login(client)
        current = client.get("/api/admin/settings")
        assert current.status_code == 200
        values = {item["key"]: item["value"] for item in current.json()["settings"]}
        assert values["ai.context"] == 4096
        assert values["ai.threads"] == 0
        assert values["ai.cpu_mode"] == "auto"

        saved = client.put(
            "/api/admin/settings",
            headers={"X-CSRF-Token": _csrf(client)},
            json={"settings": {"ai.context": 8192, "ai.threads": 4, "ai.cpu_mode": "performance"}},
        )
        assert saved.status_code == 200
        assert saved.json()["saved"] == {
            "ai.context": 8192,
            "ai.threads": 4,
            "ai.cpu_mode": "performance",
        }
        assert saved.json()["applies"] == "next_request"


def test_admin_settings_reject_unknown_and_out_of_range_values(tmp_path, monkeypatch) -> None:
    database = tmp_path / "orinoco.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    initialise_database(database)
    create_user(
        "settingsadmin",
        "a-long-admin-password-123",
        role="admin",
        database_path=database,
    )

    with TestClient(app, base_url="https://testserver") as client:
        _login(client)
        for settings in (
            {"not.allowed": True},
            {"ai.context": 513},
            {"ai.threads": True},
            {"ai.cpu_mode": "turbo"},
        ):
            response = client.put(
                "/api/admin/settings",
                headers={"X-CSRF-Token": _csrf(client)},
                json={"settings": settings},
            )
            assert response.status_code == 422


def test_application_settings_resolve_persisted_values_over_environment(tmp_path, monkeypatch) -> None:
    from orinoco.app_settings import get_application_setting
    from orinoco.db import update_application_settings

    database = tmp_path / "orinoco.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    monkeypatch.setenv("MODEL_CONTEXT", "4096")
    initialise_database(database)
    assert get_application_setting("ai.context") == 4096

    update_application_settings({"ai.context": 8192}, database_path=database)
    assert get_application_setting("ai.context") == 8192
