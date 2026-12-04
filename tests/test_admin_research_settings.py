"""Admin controls for automatic research and shared result caching."""
from fastapi.testclient import TestClient

from orinoco.db import create_user, get_application_settings, initialise_database
from orinoco.main import app
from orinoco.runtime_settings import reset_runtime_settings


def _csrf(client: TestClient) -> str:
    return client.get("/api/auth/csrf").json()["csrf_token"]


def test_admin_can_configure_automatic_research_and_cache(tmp_path, monkeypatch):
    database = tmp_path / "research-settings.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    reset_runtime_settings()
    initialise_database(database)
    create_user(
        "researchadmin",
        "a-long-admin-password-123",
        role="admin",
        database_path=database,
    )

    with TestClient(app, base_url="https://testserver") as client:
        token = _csrf(client)
        login = client.post(
            "/api/auth/login",
            headers={"X-CSRF-Token": token},
            json={
                "username": "researchadmin",
                "password": "a-long-admin-password-123",
            },
        )
        assert login.status_code == 200
        catalogue = client.get("/api/admin/settings")
        assert catalogue.status_code == 200
        settings = {item["key"]: item for item in catalogue.json()["settings"]}
        assert settings["research.auto_search"]["group"] == "Web research"
        assert settings["research.cache_enabled"]["current_value"] is True
        assert settings["research.answer_cache_enabled"]["current_value"] is True
        assert settings["research.cache_ttl_minutes"]["current_value"] == 360
        assert settings["research.background_refresh_enabled"]["current_value"] is True
        assert settings["research.refresh_interval_hours"]["current_value"] == 6
        assert settings["research.refresh_minecraft_bedrock"]["current_value"] is True
        assert settings["research.refresh_popular_plugins"]["current_value"] is False

        saved = client.put(
            "/api/admin/settings",
            headers={"X-CSRF-Token": _csrf(client)},
            json={"settings": {
                "research.auto_search": False,
                "research.cache_enabled": True,
                "research.cache_ttl_minutes": 720,
                "research.background_refresh_enabled": False,
                "research.refresh_interval_hours": 12,
                "research.refresh_popular_plugins": True,
            }},
        )
        invalid = client.put(
            "/api/admin/settings",
            headers={"X-CSRF-Token": _csrf(client)},
            json={"settings": {"research.cache_ttl_minutes": 0}},
        )

    assert saved.status_code == 200
    assert saved.json()["activation"] == "restart_required"
    assert invalid.status_code == 422
    assert get_application_settings(database_path=database) == {
        "research.auto_search": False,
        "research.cache_enabled": True,
        "research.cache_ttl_minutes": 720,
        "research.background_refresh_enabled": False,
        "research.refresh_interval_hours": 12,
        "research.refresh_popular_plugins": True,
    }
    reset_runtime_settings()
