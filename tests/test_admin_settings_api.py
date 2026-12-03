"""Security and validation tests for the staged administrator settings API."""

from fastapi.testclient import TestClient

from orinoco.db import create_user, get_application_settings, initialise_database
from orinoco.main import app


def _csrf(client: TestClient) -> str:
    return client.get("/api/auth/csrf").json()["csrf_token"]


def _sign_in(client: TestClient, username: str, password: str) -> None:
    response = client.post(
        "/api/auth/login",
        headers={"X-CSRF-Token": _csrf(client)},
        json={"username": username, "password": password},
    )
    assert response.status_code == 200


def test_admin_can_read_and_stage_typed_settings_without_claiming_activation(tmp_path, monkeypatch):
    database = tmp_path / "settings.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    monkeypatch.setenv("AI_MODEL", "qwen3:4b")
    initialise_database(database)
    create_user("settingsadmin", "a-long-admin-password-123", role="admin", database_path=database)

    with TestClient(app, base_url="https://testserver") as client:
        _sign_in(client, "settingsadmin", "a-long-admin-password-123")
        catalogue = client.get("/api/admin/settings")
        assert catalogue.status_code == 200
        body = catalogue.json()
        assert body["runtime_migration_complete"] is False
        model = next(item for item in body["settings"] if item["key"] == "ai.model")
        assert model["current_value"] == "qwen3:4b"
        assert model["activation"] == "staged_not_applied"

        response = client.put(
            "/api/admin/settings",
            headers={"X-CSRF-Token": _csrf(client)},
            json={"settings": {"ai.context": 4096, "modules.discord": True}},
        )

    assert response.status_code == 200
    assert response.json()["activation"] == "staged_not_applied"
    assert "not active" in response.json()["message"]
    assert get_application_settings(database_path=database) == {
        "ai.context": 4096,
        "modules.discord": True,
    }


def test_settings_api_requires_admin_and_csrf(tmp_path, monkeypatch):
    database = tmp_path / "settings.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    initialise_database(database)
    create_user("ordinaryuser", "a-long-user-password-456", database_path=database)

    with TestClient(app, base_url="https://testserver") as client:
        anonymous = client.get("/api/admin/settings")
        _sign_in(client, "ordinaryuser", "a-long-user-password-456")
        standard_user = client.get("/api/admin/settings")
        no_csrf = client.put("/api/admin/settings", json={"settings": {"modules.discord": True}})

    assert anonymous.status_code in {401, 403}
    assert standard_user.status_code == 403
    assert no_csrf.status_code == 403


def test_settings_api_rejects_unknown_keys_and_invalid_types_atomically(tmp_path, monkeypatch):
    database = tmp_path / "settings.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    initialise_database(database)
    create_user("settingsadmin", "a-long-admin-password-123", role="admin", database_path=database)

    with TestClient(app, base_url="https://testserver") as client:
        _sign_in(client, "settingsadmin", "a-long-admin-password-123")
        unknown = client.put(
            "/api/admin/settings",
            headers={"X-CSRF-Token": _csrf(client)},
            json={"settings": {"secrets.discord_token": "never"}},
        )
        invalid = client.put(
            "/api/admin/settings",
            headers={"X-CSRF-Token": _csrf(client)},
            json={"settings": {"ai.context": "large", "modules.discord": True}},
        )
        out_of_range = client.put(
            "/api/admin/settings",
            headers={"X-CSRF-Token": _csrf(client)},
            json={"settings": {"ai.context": 999999}},
        )

    assert unknown.status_code == 422
    assert invalid.status_code == 422
    assert out_of_range.status_code == 422
    assert get_application_settings(database_path=database) == {}


def test_keep_alive_duration_parser_is_linear_and_accepts_valid_segments():
    from orinoco.admin.settings_catalog import SETTINGS, validate_setting_value

    keep_alive = next(item for item in SETTINGS if item.key == "ai.keep_alive")
    for value in ("15m", "1h30m", "250ms", "1µs", "2s500ms", "-1"):
        assert validate_setting_value(keep_alive, value) == value
    for value in ("", "m15", "15", "15mx", "1h-2m", "0" * 120):
        try:
            validate_setting_value(keep_alive, value)
        except ValueError:
            pass
        else:
            raise AssertionError(f"Invalid keep-alive duration accepted: {value!r}")
