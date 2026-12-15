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


def test_admin_can_read_and_save_typed_settings_for_restart(tmp_path, monkeypatch):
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
        assert body["runtime_migration_complete"] is True
        model = next(item for item in body["settings"] if item["key"] == "ai.model")
        assert model["current_value"] == "qwen3:4b"
        assert model["activation"] == "active"
        assert model["choices"] == ["qwen2.5:0.5b", "qwen2.5:1.5b", "qwen2.5:3b", "qwen3:4b", "qwen3:4b-instruct"]
        catalogue_by_key = {item["key"]: item for item in body["settings"]}
        context = catalogue_by_key["ai.context"]
        assert context["current_value"] == 4096
        assert context["choices"] == ["2048", "4096", "8192"]
        assert context["minimum"] == 2048
        assert context["maximum"] == 8192
        assert catalogue_by_key["limits.memories_per_user"]["group"] == "Capacity & storage"
        assert catalogue_by_key["limits.memories_per_user"]["minimum"] == 1
        assert catalogue_by_key["limits.memories_per_user"]["maximum"] == 1000
        assert catalogue_by_key["limits.request_body_bytes"]["minimum"] == 1024
        assert catalogue_by_key["documents.user_quota_files"]["type"] == "integer"
        assert catalogue_by_key["documents.shared_quota_bytes"]["group"] == "Documents"
        assert catalogue_by_key["hosting.panel_url"]["example"] == "https://panel.example.com"
        assert catalogue_by_key["business.whmcs_url"]["example"] == "https://billing.example.com/clientarea.php"
        assert catalogue_by_key["business.website_url"]["example"] == "https://www.example.com"
        assert catalogue_by_key["security.trusted_proxy_ips"]["example"].startswith("192.0.2.10")
        assert catalogue_by_key["ai.model"]["example"] == ""

        response = client.put(
            "/api/admin/settings",
            headers={"X-CSRF-Token": _csrf(client)},
            json={"settings": {"ai.model": "qwen2.5:1.5b", "ai.auto_download_model": False, "ai.context": 4096, "modules.discord": True}},
        )

    assert response.status_code == 200
    assert response.json()["activation"] == "restart_required"
    assert "Restart Orinoco" in response.json()["message"]
    assert get_application_settings(database_path=database) == {
        "ai.model": "qwen2.5:1.5b",
        "ai.auto_download_model": False,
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

    model = next(item for item in SETTINGS if item.key == "ai.model")
    assert len(model.choices) > 1
    assert validate_setting_value(model, "custom-local-model:latest") == "custom-local-model:latest"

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



def test_admin_can_configure_backup_schedule_timezone_and_s3_destination(tmp_path, monkeypatch):
    database = tmp_path / "backup-settings.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    initialise_database(database)
    create_user("backupadmin", "a-long-admin-password-789", role="admin", database_path=database)

    with TestClient(app, base_url="https://testserver") as client:
        _sign_in(client, "backupadmin", "a-long-admin-password-789")
        response = client.put(
            "/api/admin/settings",
            headers={"X-CSRF-Token": _csrf(client)},
            json={"settings": {
                "system.timezone": "Europe/London",
                "backups.enabled": True,
                "backups.time": "04:30",
                "backups.retention_days": 30,
                "backups.s3_endpoint": "https://objects.example.test",
                "backups.s3_bucket": "private-orinoco",
                "backups.s3_region": "eu-west-2",
                "backups.s3_prefix": "nightly/orinoco",
            }},
        )

    assert response.status_code == 200
    assert response.json()["activation"] == "restart_required"
    assert get_application_settings(database_path=database) == {
        "system.timezone": "Europe/London",
        "backups.enabled": True,
        "backups.time": "04:30",
        "backups.retention_days": 30,
        "backups.s3_endpoint": "https://objects.example.test",
        "backups.s3_bucket": "private-orinoco",
        "backups.s3_region": "eu-west-2",
        "backups.s3_prefix": "nightly/orinoco",
    }


def test_admin_backup_settings_reject_invalid_schedule_and_timezone(tmp_path, monkeypatch):
    database = tmp_path / "backup-settings-invalid.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    initialise_database(database)
    create_user("backupadmin", "a-long-admin-password-789", role="admin", database_path=database)

    with TestClient(app, base_url="https://testserver") as client:
        _sign_in(client, "backupadmin", "a-long-admin-password-789")
        invalid_time = client.put(
            "/api/admin/settings",
            headers={"X-CSRF-Token": _csrf(client)},
            json={"settings": {"backups.time": "3am"}},
        )
        invalid_timezone = client.put(
            "/api/admin/settings",
            headers={"X-CSRF-Token": _csrf(client)},
            json={"settings": {"system.timezone": "Not/A_Timezone"}},
        )
        invalid_endpoint = client.put(
            "/api/admin/settings",
            headers={"X-CSRF-Token": _csrf(client)},
            json={"settings": {"backups.s3_endpoint": "http://objects.example.test"}},
        )

    assert invalid_time.status_code == 422
    assert invalid_timezone.status_code == 422
    assert invalid_endpoint.status_code == 422
    assert get_application_settings(database_path=database) == {}



def test_discord_acknowledgement_settings_are_bounded_and_editable(tmp_path, monkeypatch):
    database = tmp_path / "discord-settings.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    initialise_database(database)
    create_user("discordsettingsadmin", "a-long-admin-password-123", role="admin", database_path=database)

    with TestClient(app, base_url="https://testserver") as client:
        _sign_in(client, "discordsettingsadmin", "a-long-admin-password-123")
        saved = client.put(
            "/api/admin/settings",
            headers={"X-CSRF-Token": _csrf(client)},
            json={"settings": {
                "limits.max_pending_generations": 0,
                "discord.queue_size": 24,
                "discord.ack_delay_seconds": "4.5",
                "discord.ack_processing_message": "A" * 1800,
            }},
        )
        too_long = client.put(
            "/api/admin/settings",
            headers={"X-CSRF-Token": _csrf(client)},
            json={"settings": {"discord.ack_processing_message": "A" * 1801}},
        )
        invalid_queue = client.put(
            "/api/admin/settings",
            headers={"X-CSRF-Token": _csrf(client)},
            json={"settings": {"discord.queue_size": 1000}},
        )

    assert saved.status_code == 200
    assert too_long.status_code == 422
    assert invalid_queue.status_code == 422



def test_discord_acknowledgement_delay_preserves_fractional_legacy_range(tmp_path, monkeypatch):
    database = tmp_path / "discord-delay-settings.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    initialise_database(database)
    create_user("discorddelayadmin", "a-long-admin-password-123", role="admin", database_path=database)

    with TestClient(app, base_url="https://testserver") as client:
        _sign_in(client, "discorddelayadmin", "a-long-admin-password-123")
        headers = {"X-CSRF-Token": _csrf(client)}
        valid = client.put("/api/admin/settings", headers=headers, json={"settings": {"discord.ack_delay_seconds": "0.5"}})
        invalid_low = client.put("/api/admin/settings", headers=headers, json={"settings": {"discord.ack_delay_seconds": "0.4"}})
        invalid_high = client.put("/api/admin/settings", headers=headers, json={"settings": {"discord.ack_delay_seconds": "10.1"}})

    assert valid.status_code == 200
    assert invalid_low.status_code == 422
    assert invalid_high.status_code == 422



def test_admin_rate_limits_are_bounded(tmp_path, monkeypatch):
    database = tmp_path / "rate-limit-settings.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    initialise_database(database)
    create_user("ratelimitsettingsadmin", "a-long-admin-password-123", role="admin", database_path=database)

    with TestClient(app, base_url="https://testserver") as client:
        _sign_in(client, "ratelimitsettingsadmin", "a-long-admin-password-123")
        headers = {"X-CSRF-Token": _csrf(client)}
        saved = client.put(
            "/api/admin/settings",
            headers=headers,
            json={"settings": {
                "limits.chat_requests_per_minute": 25,
                "discord.user_rate_limit": 20,
                "discord.channel_rate_limit": 60,
            }},
        )
        invalid_chat = client.put(
            "/api/admin/settings",
            headers=headers,
            json={"settings": {"limits.chat_requests_per_minute": 0}},
        )
        invalid_channel = client.put(
            "/api/admin/settings",
            headers=headers,
            json={"settings": {"discord.channel_rate_limit": 1000}},
        )

    assert saved.status_code == 200
    assert invalid_chat.status_code == 422
    assert invalid_channel.status_code == 422



def test_admin_security_settings_reject_broad_or_invalid_proxy_ranges(tmp_path, monkeypatch):
    database = tmp_path / "security-settings.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    initialise_database(database)
    create_user("securitysettingsadmin", "a-long-admin-password-123", role="admin", database_path=database)

    with TestClient(app, base_url="https://testserver") as client:
        _sign_in(client, "securitysettingsadmin", "a-long-admin-password-123")
        headers = {"X-CSRF-Token": _csrf(client)}
        valid = client.put(
            "/api/admin/settings",
            headers=headers,
            json={"settings": {
                "security.cookie_secure": True,
                "security.trusted_proxy_ips": "127.0.0.1,10.20.30.0/24",
            }},
        )
        broad = client.put(
            "/api/admin/settings",
            headers=headers,
            json={"settings": {"security.trusted_proxy_ips": "10.0.0.0/8"}},
        )
        invalid = client.put(
            "/api/admin/settings",
            headers=headers,
            json={"settings": {"security.trusted_proxy_ips": "not-an-ip"}},
        )
        wildcard = client.put(
            "/api/admin/settings",
            headers=headers,
            json={"settings": {"security.trusted_proxy_ips": "0.0.0.0/0"}},
        )

    assert valid.status_code == 200
    assert broad.status_code == 422
    assert invalid.status_code == 422
    assert wildcard.status_code == 422
