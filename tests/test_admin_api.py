"""Tests for administrator account management and password changes."""

from fastapi.testclient import TestClient

from orinoco.db import create_user, initialise_database
from orinoco.main import app


def sign_in(client: TestClient, username: str, password: str) -> None:
    csrf = client.get("/api/auth/csrf").json()["csrf_token"]
    response = client.post(
        "/api/auth/login",
        headers={"X-CSRF-Token": csrf},
        json={"username": username, "password": password},
    )
    assert response.status_code == 200


def csrf(client: TestClient) -> str:
    return client.get("/api/auth/csrf").json()["csrf_token"]


def test_admin_can_create_and_suspend_standard_user(tmp_path, monkeypatch) -> None:
    database = tmp_path / "orinoco.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    initialise_database(database)
    create_user("adminuser", "a-long-admin-password-123", role="admin", database_path=database)

    with TestClient(app, base_url="https://testserver") as client:
        sign_in(client, "adminuser", "a-long-admin-password-123")
        response = client.post(
            "/api/admin/users",
            headers={"X-CSRF-Token": csrf(client)},
            json={"username": "newuser", "password": "a-long-user-password-456"},
        )
        assert response.status_code == 201
        new_user_id = response.json()["user"]["id"]

        listing = client.get("/api/admin/users")
        assert listing.status_code == 200
        assert any(user["username"] == "newuser" for user in listing.json()["users"])

        suspended = client.patch(
            f"/api/admin/users/{new_user_id}",
            headers={"X-CSRF-Token": csrf(client)},
            json={"active": False},
        )
        assert suspended.status_code == 200

    from orinoco.db import authenticate_user

    assert authenticate_user(
        "newuser", "a-long-user-password-456", database_path=database
    ) is None


def test_standard_user_cannot_access_admin_api(tmp_path, monkeypatch) -> None:
    database = tmp_path / "orinoco.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    initialise_database(database)
    create_user("normaluser", "a-long-user-password-456", database_path=database)

    with TestClient(app, base_url="https://testserver") as client:
        sign_in(client, "normaluser", "a-long-user-password-456")
        response = client.get("/api/admin/users")
        diagnostics_response = client.get("/api/admin/diagnostics")
        bundle_response = client.post(
            "/api/admin/diagnostics/support-bundle",
            headers={"X-CSRF-Token": csrf(client)},
        )

    assert response.status_code == 403
    assert diagnostics_response.status_code == 403
    assert bundle_response.status_code == 403


def test_admin_cannot_suspend_self_or_last_admin(tmp_path, monkeypatch) -> None:
    database = tmp_path / "orinoco.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    initialise_database(database)
    admin = create_user("adminuser", "a-long-admin-password-123", role="admin", database_path=database)

    with TestClient(app, base_url="https://testserver") as client:
        sign_in(client, "adminuser", "a-long-admin-password-123")
        response = client.patch(
            f"/api/admin/users/{admin.id}",
            headers={"X-CSRF-Token": csrf(client)},
            json={"active": False},
        )

    assert response.status_code == 400


def test_user_can_change_password_and_session_is_rotated(tmp_path, monkeypatch) -> None:
    database = tmp_path / "orinoco.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    initialise_database(database)
    create_user("nugget", "a-long-test-password-123", database_path=database)

    with TestClient(app, base_url="https://testserver") as client:
        sign_in(client, "nugget", "a-long-test-password-123")
        response = client.post(
            "/api/auth/password",
            headers={"X-CSRF-Token": csrf(client)},
            json={
                "current_password": "a-long-test-password-123",
                "new_password": "a-new-secure-password-789",
            },
        )
        assert response.status_code == 200
        assert client.get("/api/auth/me").json()["authenticated"] is True

    from orinoco.db import authenticate_user

    assert authenticate_user(
        "nugget", "a-new-secure-password-789", database_path=database
    ) is not None



def test_admin_can_run_diagnostics(tmp_path, monkeypatch) -> None:
    from orinoco import diagnostics

    async def fake_diagnostics():
        return {"status": "pass", "version": "test", "checks": []}

    monkeypatch.setattr(diagnostics, "run_diagnostics", fake_diagnostics)
    database = tmp_path / "orinoco.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    initialise_database(database)
    create_user("adminuser", "a-long-admin-password-123", role="admin", database_path=database)

    with TestClient(app, base_url="https://testserver") as client:
        sign_in(client, "adminuser", "a-long-admin-password-123")
        response = client.get("/api/admin/diagnostics")

    assert response.status_code == 200
    assert response.json() == {"status": "pass", "version": "test", "checks": []}



def test_admin_can_download_support_bundle(tmp_path, monkeypatch) -> None:
    from orinoco import diagnostics

    async def fake_bundle(*, snapshot_lines=500):
        return b"safe-test-zip"

    monkeypatch.setattr(diagnostics, "build_support_bundle", fake_bundle)
    database = tmp_path / "orinoco.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    initialise_database(database)
    create_user("adminuser", "a-long-admin-password-123", role="admin", database_path=database)

    with TestClient(app, base_url="https://testserver") as client:
        sign_in(client, "adminuser", "a-long-admin-password-123")
        missing_csrf = client.post("/api/admin/diagnostics/support-bundle")
        legacy_get = client.get("/api/admin/diagnostics/support-bundle")
        response = client.post(
            "/api/admin/diagnostics/support-bundle",
            headers={"X-CSRF-Token": csrf(client)},
        )

    assert missing_csrf.status_code == 403
    assert legacy_get.status_code == 405
    assert response.status_code == 200
    assert response.content == b"safe-test-zip"
    assert response.headers["content-type"] == "application/zip"
    assert "no-store" in response.headers["cache-control"]



def test_admin_can_download_error_log_and_standard_user_cannot(tmp_path, monkeypatch):
    from orinoco import diagnostics

    monkeypatch.setattr(diagnostics, "build_error_log", lambda: "safe redacted log")
    database = tmp_path / "orinoco.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    initialise_database(database)
    create_user("adminuser", "a-long-admin-password-123", role="admin", database_path=database)
    create_user("normaluser", "a-long-user-password-456", database_path=database)

    with TestClient(app, base_url="https://testserver") as client:
        anonymous = client.get("/api/admin/diagnostics/error-log")
        sign_in(client, "normaluser", "a-long-user-password-456")
        standard_user = client.get("/api/admin/diagnostics/error-log")
        sign_in(client, "adminuser", "a-long-admin-password-123")
        response = client.get("/api/admin/diagnostics/error-log")

    assert anonymous.status_code in {401, 403}
    assert standard_user.status_code == 403
    assert response.status_code == 200
    assert response.text == "safe redacted log"
    assert response.headers["content-type"].startswith("text/plain")
    assert 'filename="orinoco-error-log.txt"' in response.headers["content-disposition"]
    assert "no-store" in response.headers["cache-control"]



def test_pastebin_preview_and_publish_are_admin_only_csrf_protected_and_match_preview(tmp_path, monkeypatch):
    from orinoco import pastebin

    safe_report = "ORINOCO AI — REDACTED SUPPORT REPORT\\nSafe report"

    async def fake_preview(*, snapshot_lines=500):
        return safe_report

    async def fake_publish(content):
        assert content == safe_report
        return "https://pastebin.com/Ab12Cd34"

    monkeypatch.setattr(pastebin, "build_pastebin_preview", fake_preview)
    monkeypatch.setattr(pastebin, "publish_pastebin_report", fake_publish)
    monkeypatch.setattr(pastebin, "create_preview_token", lambda content, **kwargs: "signed-preview")
    monkeypatch.setattr(
        pastebin, "validate_preview_token",
        lambda token, content, **kwargs: token == "signed-preview" and content == safe_report,
    )
    database = tmp_path / "orinoco.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    initialise_database(database)
    create_user("adminuser", "a-long-admin-password-123", role="admin", database_path=database)
    create_user("normaluser", "a-long-user-password-456", database_path=database)

    with TestClient(app, base_url="https://testserver") as client:
        sign_in(client, "adminuser", "a-long-admin-password-123")
        no_csrf = client.post("/api/admin/diagnostics/pastebin/preview")
        preview = client.post(
            "/api/admin/diagnostics/pastebin/preview?snapshot_lines=500",
            headers={"X-CSRF-Token": csrf(client)},
        )
        publish = client.post(
            "/api/admin/diagnostics/pastebin/publish",
            headers={"X-CSRF-Token": csrf(client)},
            json={"content": safe_report, "snapshot_lines": 500, "preview_token": "signed-preview"},
        )
        sign_in(client, "normaluser", "a-long-user-password-456")
        standard_user = client.post(
            "/api/admin/diagnostics/pastebin/publish",
            headers={"X-CSRF-Token": csrf(client)},
            json={"content": safe_report, "snapshot_lines": 500, "preview_token": "signed-preview"},
        )

    assert no_csrf.status_code == 403
    assert preview.status_code == 200
    assert preview.json() == {"content": safe_report, "preview_token": "signed-preview"}
    assert publish.status_code == 200
    assert publish.json() == {"url": "https://pastebin.com/Ab12Cd34"}
    assert standard_user.status_code == 403


def test_pastebin_publish_rejects_tampered_or_invalid_preview_token(tmp_path, monkeypatch):
    from orinoco import pastebin

    async def should_not_publish(content):
        raise AssertionError("A stale preview must not be published")

    monkeypatch.setattr(pastebin, "validate_preview_token", lambda *args, **kwargs: False)
    monkeypatch.setattr(pastebin, "publish_pastebin_report", should_not_publish)
    database = tmp_path / "orinoco.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    initialise_database(database)
    create_user("adminuser", "a-long-admin-password-123", role="admin", database_path=database)

    with TestClient(app, base_url="https://testserver") as client:
        sign_in(client, "adminuser", "a-long-admin-password-123")
        response = client.post(
            "/api/admin/diagnostics/pastebin/publish",
            headers={"X-CSRF-Token": csrf(client)},
            json={"content": "ORINOCO AI — REDACTED SUPPORT REPORT\\nEdited report", "snapshot_lines": 500, "preview_token": "invalid-preview"},
        )

    assert response.status_code == 409


def test_operational_alert_routes_are_admin_only_and_acknowledgement_requires_csrf(tmp_path, monkeypatch):
    from orinoco.db import record_operational_alert

    database = tmp_path / "orinoco.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    initialise_database(database)
    admin = create_user("alertadmin", "a-long-admin-password-123", role="admin", database_path=database)
    create_user("alertuser", "a-long-user-password-456", database_path=database)
    record_operational_alert(
        "discord.queue_stuck", "queue_stuck", "discord", "warning", True,
        database_path=database,
    )

    with TestClient(app, base_url="https://testserver") as client:
        anonymous_list = client.get("/api/admin/alerts")
        sign_in(client, "alertuser", "a-long-user-password-456")
        ordinary_list = client.get("/api/admin/alerts")
        ordinary_ack = client.post(
            "/api/admin/alerts/discord.queue_stuck/acknowledge",
            headers={"X-CSRF-Token": csrf(client)},
        )
        sign_in(client, "alertadmin", "a-long-admin-password-123")
        missing_csrf = client.post("/api/admin/alerts/discord.queue_stuck/acknowledge")
        listing = client.get("/api/admin/alerts?active_only=true")
        acknowledged = client.post(
            "/api/admin/alerts/discord.queue_stuck/acknowledge",
            headers={"X-CSRF-Token": csrf(client)},
        )
        repeated = client.post(
            "/api/admin/alerts/discord.queue_stuck/acknowledge",
            headers={"X-CSRF-Token": csrf(client)},
        )

    assert anonymous_list.status_code in {401, 403}
    assert ordinary_list.status_code == 403
    assert ordinary_ack.status_code == 403
    assert missing_csrf.status_code == 403
    assert listing.status_code == 200
    assert len(listing.json()["alerts"]) == 1
    assert listing.json()["alerts"][0]["status"] == "active"
    assert acknowledged.status_code == 200
    assert acknowledged.json()["alert_key"] == "discord.queue_stuck"
    assert acknowledged.json()["acknowledged_by_user_id"] == admin.id
    assert repeated.json() == acknowledged.json()


def test_operational_alert_acknowledgement_reports_missing_and_recovered_alerts(tmp_path, monkeypatch):
    from orinoco.db import record_operational_alert

    database = tmp_path / "orinoco.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    initialise_database(database)
    create_user("alertadmin", "a-long-admin-password-123", role="admin", database_path=database)

    with TestClient(app, base_url="https://testserver") as client:
        sign_in(client, "alertadmin", "a-long-admin-password-123")
        headers = {"X-CSRF-Token": csrf(client)}
        missing = client.post(
            "/api/admin/alerts/discord.queue_stuck/acknowledge", headers=headers,
        )
        record_operational_alert(
            "discord.queue_stuck", "queue_stuck", "discord", "warning", True,
            database_path=database,
        )
        record_operational_alert(
            "discord.queue_stuck", "queue_stuck", "discord", "warning", False,
            database_path=database,
        )
        recovered = client.post(
            "/api/admin/alerts/discord.queue_stuck/acknowledge",
            headers={"X-CSRF-Token": csrf(client)},
        )

    assert missing.status_code == 404
    assert recovered.status_code == 409



def test_component_registry_is_admin_only_and_reports_metadata_not_live_health(tmp_path, monkeypatch):
    database = tmp_path / "orinoco.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    initialise_database(database)
    create_user("registryadmin", "a-long-admin-password-123", role="admin", database_path=database)
    create_user("registryuser", "a-long-user-password-456", database_path=database)

    with TestClient(app, base_url="https://testserver") as client:
        anonymous = client.get("/api/admin/components")
        sign_in(client, "registryuser", "a-long-user-password-456")
        ordinary = client.get("/api/admin/components")
        sign_in(client, "registryadmin", "a-long-admin-password-123")
        response = client.get("/api/admin/components")

    assert anonymous.status_code in {401, 403}
    assert ordinary.status_code == 403
    assert response.status_code == 200
    payload = response.json()
    assert payload["schema_version"] == 1
    components = {item["id"]: item for item in payload["components"]}
    assert {"orinoco-core", "ollama", "discord", "hosting-monitoring", "host-worker"} <= set(components)
    assert components["host-worker"]["installation_separate"] is True
    assert components["host-worker"]["configuration_state"] == "not-integrated"
    assert all(item["health_state"] == "not-checked" for item in components.values())
    assert all("secret" not in str(item).lower() for item in components.values())


def test_component_registry_returns_defensive_manifest_copies():
    from orinoco.components import list_component_manifests

    first = list_component_manifests()
    first[0]["name"] = "tampered"
    first[0]["health_checks"].append("arbitrary-command")
    second = list_component_manifests()
    assert second[0]["name"] == "Orinoco application"
    assert "arbitrary-command" not in second[0]["health_checks"]

def test_component_registry_maps_only_allowlisted_fresh_watchdog_observations(monkeypatch):
    from orinoco.components import component_registry_snapshot

    monkeypatch.setattr(
        "orinoco.runtime_settings.get_runtime_setting",
        lambda key: {"modules.discord": True, "modules.hosting_monitoring": False}[key],
    )
    report = {
        "status": "degraded",
        "components": [
            {"name": "web", "status": "healthy", "observed_at": "2026-12-23T12:00:00+00:00"},
            {"name": "database", "status": "healthy", "observed_at": "2026-12-23T12:00:00+00:00"},
            {"name": "disk_space", "status": "healthy", "observed_at": "2026-12-23T12:00:00+00:00"},
            {"name": "resources", "status": "degraded", "observed_at": "2026-12-23T12:00:00+00:00"},
            {"name": "model_readiness", "status": "healthy", "observed_at": "2026-12-23T12:00:00+00:00"},
            {"name": "worker.discord", "status": "healthy", "observed_at": "2026-12-23T12:00:00+00:00"},
            {"name": "worker.discord_queue", "status": "healthy", "observed_at": "2026-12-23T12:00:00+00:00"},
            {"name": "worker.hosting_monitoring", "status": "healthy", "observed_at": "2026-12-23T12:00:00+00:00"},
            {"name": "customer.secret", "status": "unhealthy", "observed_at": "2026-12-23T12:00:00+00:00"},
        ],
    }
    payload = component_registry_snapshot(health_report=report)
    components = {item["id"]: item for item in payload["components"]}
    assert components["orinoco-core"]["health_state"] == "degraded"
    assert components["ollama"]["health_state"] == "healthy"
    assert components["discord"]["health_state"] == "healthy"
    assert components["hosting-monitoring"]["health_state"] == "healthy"
    assert components["host-worker"]["health_state"] == "not-checked"
    assert all("customer.secret" not in str(item) for item in components.values())


def test_component_registry_unknown_when_watchdog_observation_missing():
    from orinoco.components import component_registry_snapshot

    payload = component_registry_snapshot(health_report={"components": []})
    components = {item["id"]: item for item in payload["components"]}
    assert components["orinoco-core"]["health_state"] == "not-checked"
    assert components["host-worker"]["health_state"] == "not-checked"


def test_host_worker_release_manifest_and_script_are_admin_only_and_fail_closed_until_verified(tmp_path, monkeypatch):
    database = tmp_path / "orinoco.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    initialise_database(database)
    create_user("hostadmin", "a-long-admin-password-123", role="admin", database_path=database)
    create_user("hostuser", "a-long-user-password-456", database_path=database)

    with TestClient(app, base_url="https://testserver") as client:
        anonymous_manifest = client.get("/api/admin/host-worker/release")
        sign_in(client, "hostuser", "a-long-user-password-456")
        standard_manifest = client.get("/api/admin/host-worker/release")
        sign_in(client, "hostadmin", "a-long-admin-password-123")
        manifest = client.get("/api/admin/host-worker/release")
        script = client.get("/api/admin/host-worker/install-script")

    assert anonymous_manifest.status_code in {401, 403}
    assert standard_manifest.status_code == 403
    assert manifest.status_code == 200
    assert manifest.json()["component_id"] == "host-worker"
    assert manifest.json()["available"] is False
    assert script.status_code == 503
    assert "No verified Host Worker release" in script.json()["detail"]


def test_host_worker_install_script_endpoint_returns_only_generated_text_for_admin(tmp_path, monkeypatch):
    from orinoco import host_worker_release

    monkeypatch.setattr(host_worker_release, "_ARCHIVE_SHA256", "b" * 64)
    database = tmp_path / "orinoco.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    initialise_database(database)
    create_user("hostadmin", "a-long-admin-password-123", role="admin", database_path=database)

    with TestClient(app, base_url="https://testserver") as client:
        sign_in(client, "hostadmin", "a-long-admin-password-123")
        response = client.get("/api/admin/host-worker/install-script")

    assert response.status_code == 200
    payload = response.json()
    assert payload["component_id"] == "host-worker"
    assert payload["version"] == "0.3.0"
    assert payload["sha256"] == "b" * 64
    assert payload["execution_boundary"] == "copy-and-run-explicitly-on-target-host"
    assert "sha256sum --check" in payload["script"]
    assert "sudo bash" in payload["script"]



def test_host_worker_admin_routes_are_csrf_protected_and_return_token_once(tmp_path, monkeypatch):
    import hashlib
    import sqlite3

    database = tmp_path / "orinoco.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    initialise_database(database)
    admin = create_user("hostadmin", "a-long-admin-password-123", role="admin", database_path=database)
    owner = create_user("hostowner", "a-long-owner-password-456", database_path=database)
    create_user("hostordinary", "a-long-user-password-789", database_path=database)

    with TestClient(app, base_url="https://testserver") as client:
        anonymous_list = client.get("/api/admin/host-workers")
        sign_in(client, "hostordinary", "a-long-user-password-789")
        ordinary_list = client.get("/api/admin/host-workers")
        ordinary_create = client.post(
            "/api/admin/host-workers",
            headers={"X-CSRF-Token": csrf(client)},
            json={"owner_user_id": owner.id, "display_name": "Node London"},
        )
        sign_in(client, "hostadmin", "a-long-admin-password-123")
        missing_csrf = client.post(
            "/api/admin/host-workers",
            json={"owner_user_id": owner.id, "display_name": "Node London"},
        )
        invalid_owner = client.post(
            "/api/admin/host-workers",
            headers={"X-CSRF-Token": csrf(client)},
            json={"owner_user_id": admin.id, "display_name": "Admin node"},
        )
        created = client.post(
            "/api/admin/host-workers",
            headers={"X-CSRF-Token": csrf(client)},
            json={"owner_user_id": owner.id, "display_name": "Node London"},
        )
        host_id = created.json()["host"]["host_id"]
        missing_token_csrf = client.post(
            f"/api/admin/host-workers/{host_id}/pairing-token",
            json={"ttl_seconds": 300},
        )
        first_token = client.post(
            f"/api/admin/host-workers/{host_id}/pairing-token",
            headers={"X-CSRF-Token": csrf(client)},
            json={"ttl_seconds": 300},
        )
        listed = client.get("/api/admin/host-workers")
        second_token = client.post(
            f"/api/admin/host-workers/{host_id}/pairing-token",
            headers={"X-CSRF-Token": csrf(client)},
            json={"ttl_seconds": 300},
        )
        revoked = client.post(
            f"/api/admin/host-workers/{host_id}/revoke",
            headers={"X-CSRF-Token": csrf(client)},
        )
        issue_after_revoke = client.post(
            f"/api/admin/host-workers/{host_id}/pairing-token",
            headers={"X-CSRF-Token": csrf(client)},
            json={"ttl_seconds": 300},
        )

    assert anonymous_list.status_code in {401, 403}
    assert ordinary_list.status_code == 403
    assert ordinary_create.status_code == 403
    assert missing_csrf.status_code == 403
    assert invalid_owner.status_code == 404
    assert created.status_code == 201
    assert created.json()["host"]["status"] == "pending_pairing"
    assert missing_token_csrf.status_code == 403
    assert first_token.status_code == 200
    assert first_token.headers["cache-control"] == "no-store, private"
    assert first_token.headers["pragma"] == "no-cache"
    assert first_token.headers["referrer-policy"] == "no-referrer"
    assert second_token.status_code == 200
    assert first_token.json()["token"] != second_token.json()["token"]
    assert "token" not in listed.json()["hosts"][0]
    assert revoked.status_code == 200
    assert revoked.json() == {"revoked": True}
    assert issue_after_revoke.status_code == 409

    first_hash = hashlib.sha256(first_token.json()["token"].encode("ascii")).hexdigest()
    second_hash = hashlib.sha256(second_token.json()["token"].encode("ascii")).hexdigest()
    with sqlite3.connect(database) as connection:
        rows = {
            row[0]: row[1]
            for row in connection.execute(
                "SELECT token_hash, revoked_at FROM host_worker_enrolments"
            )
        }
        state = connection.execute(
            "SELECT status FROM host_worker_hosts WHERE host_id=?", (host_id,)
        ).fetchone()[0]
    assert rows[first_hash] is not None
    assert rows[second_hash] is not None
    assert state == "revoked"



def test_host_worker_ca_is_admin_only_and_initialized_explicitly(tmp_path, monkeypatch):
    database = tmp_path / "orinoco.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    initialise_database(database)
    create_user("caadmin", "a-long-admin-password-123", role="admin", database_path=database)
    create_user("causer", "a-long-user-password-456", database_path=database)

    with TestClient(app, base_url="https://testserver") as client:
        anonymous = client.get("/api/admin/host-worker/ca/status")
        sign_in(client, "causer", "a-long-user-password-456")
        standard_user = client.get("/api/admin/host-worker/ca/status")
        denied_init = client.post(
            "/api/admin/host-worker/ca/initialize",
            headers={"X-CSRF-Token": csrf(client)},
        )
        sign_in(client, "caadmin", "a-long-admin-password-123")
        before = client.get("/api/admin/host-worker/ca/status")
        assert before.status_code == 200
        assert before.json()["initialized"] is False
        assert not (tmp_path / "host-worker-ca" / "host-worker-ca-key.pem").exists()
        initialized = client.post(
            "/api/admin/host-worker/ca/initialize",
            headers={"X-CSRF-Token": csrf(client)},
        )
        initialized_again = client.post(
            "/api/admin/host-worker/ca/initialize",
            headers={"X-CSRF-Token": csrf(client)},
        )
        status = client.get("/api/admin/host-worker/ca/status")
        certificate = client.get("/api/admin/host-worker/ca/certificate")

    assert anonymous.status_code in {401, 403}
    assert standard_user.status_code == 403
    assert denied_init.status_code == 403
    assert initialized.status_code == 200
    assert initialized_again.status_code == 200
    payload = initialized.json()
    assert initialized_again.json()["fingerprint_sha256"] == payload["fingerprint_sha256"]
    assert initialized_again.json()["ca_certificate_pem"] == payload["ca_certificate_pem"]
    assert payload["initialized"] is True
    assert len(payload["fingerprint_sha256"]) == 64
    assert "BEGIN CERTIFICATE" in payload["ca_certificate_pem"]
    assert "PRIVATE KEY" not in payload["ca_certificate_pem"]
    assert status.json()["initialized"] is True
    assert certificate.status_code == 200
    assert certificate.headers["cache-control"] == "no-store, private"
    assert b"BEGIN CERTIFICATE" in certificate.content
    key_path = tmp_path / "host-worker-ca" / "host-worker-ca-key.pem"
    assert key_path.stat().st_mode & 0o777 == 0o600



def test_host_worker_test_centre_route_is_admin_csrf_protected_and_records_failure(tmp_path, monkeypatch):
    database = tmp_path / "orinoco.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    initialise_database(database)
    admin = create_user("testcentreadminapi", "a-long-admin-password-123", role="admin", database_path=database)
    owner = create_user("testcentreownerapi", "a-long-owner-password-456", database_path=database)
    from orinoco.host_worker.store import create_host_record
    host = create_host_record(
        owner_user_id=owner.id,
        display_name="Not yet paired",
        created_by_user_id=admin.id,
        database_path=database,
    )

    with TestClient(app, base_url="https://testserver") as client:
        sign_in(client, "testcentreadminapi", "a-long-admin-password-123")
        missing_csrf = client.post(
            f"/api/admin/host-workers/{host['host_id']}/test-centre/verify"
        )
        verified = client.post(
            f"/api/admin/host-workers/{host['host_id']}/test-centre/verify",
            headers={"X-CSRF-Token": csrf(client)},
        )
        listed = client.get("/api/admin/host-workers")

    assert missing_csrf.status_code == 403
    assert verified.status_code == 200
    assert verified.json()["status"] == "failed"
    assert verified.json()["verified"] is False
    assert any(check["check_id"] == "host_pairing" and check["status"] == "failed" for check in verified.json()["checks"])
    assert verified.headers["cache-control"] == "no-store, private"
    assert listed.json()["hosts"][0]["last_test_run_status"] == "failed"
    assert listed.json()["hosts"][0]["last_test_run_id"] == verified.json()["run_id"]
    assert listed.json()["hosts"][0]["last_test_run_correlation_id"] == verified.json()["correlation_id"]
    assert listed.json()["hosts"][0]["status"] == "pending_pairing"
    assert listed.json()["hosts"][0]["heartbeat_state"] == "unknown"
