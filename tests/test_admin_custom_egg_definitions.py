"""Administrator API for safe custom game server definition drafts."""

from fastapi.testclient import TestClient

from orinoco.db import create_user, initialise_database
from orinoco.main import app
from orinoco.runtime_settings import reset_runtime_settings


def _csrf(client: TestClient) -> str:
    return client.get("/api/auth/csrf").json()["csrf_token"]


def _login(client: TestClient, username: str, password: str) -> None:
    response = client.post(
        "/api/auth/login",
        headers={"X-CSRF-Token": _csrf(client)},
        json={"username": username, "password": password},
    )
    assert response.status_code == 200


def _definition() -> dict[str, object]:
    return {
        "name": "Example Custom Server",
        "author": "support@example.invalid",
        "description": "Administrator-authored test definition",
        "startup": "java -jar server.jar",
        "config": {"files": {}, "startup": {}, "logs": {}, "stop": "stop"},
        "scripts": {
            "installation": {
                "script": "echo install",
                "container": "ghcr.io/example/installers:java",
                "entrypoint": "bash",
            }
        },
        "docker_images": {"Java 21": "ghcr.io/example/yolks:java_21"},
    }


def test_admin_can_create_list_review_and_export_custom_definition(tmp_path, monkeypatch):
    database = tmp_path / "custom-definition-api.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    reset_runtime_settings()
    initialise_database(database)
    create_user("customadmin", "a-long-admin-password-123", role="admin", database_path=database)

    with TestClient(app, base_url="https://testserver") as client:
        _login(client, "customadmin", "a-long-admin-password-123")
        headers = {"X-CSRF-Token": _csrf(client)}
        created = client.post(
            "/api/admin/eggs/custom",
            headers=headers,
            json={"definition": _definition()},
        )
        assert created.status_code == 201
        result = created.json()
        assert result["status"] == "draft"
        assert result["id"].startswith("custom-")
        assert len(result["sha256"]) == 64

        listed = client.get("/api/admin/eggs/custom")
        assert listed.status_code == 200
        assert listed.json()["definitions"][0]["id"] == result["id"]

        review = client.get(f"/api/admin/eggs/catalogue/{result['id']}/review")
        assert review.status_code == 200
        version_id = review.json()["versions"][0]["id"]

        exported = client.get(
            f"/api/admin/eggs/catalogue/{result['id']}/export/{version_id}"
        )
        assert exported.status_code == 200
        assert exported.json()["name"] == "Example Custom Server"
        assert exported.headers["x-orinoco-source-sha256"] == result["sha256"]


def test_custom_definition_creation_requires_admin_and_csrf(tmp_path, monkeypatch):
    database = tmp_path / "custom-definition-access.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    reset_runtime_settings()
    initialise_database(database)
    create_user("customuser", "a-long-user-password-123", role="user", database_path=database)
    create_user("customadmin", "a-long-admin-password-123", role="admin", database_path=database)

    with TestClient(app, base_url="https://testserver") as client:
        _login(client, "customuser", "a-long-user-password-123")
        assert client.get("/api/admin/eggs/custom").status_code == 403

    with TestClient(app, base_url="https://testserver") as client:
        _login(client, "customadmin", "a-long-admin-password-123")
        missing_csrf = client.post(
            "/api/admin/eggs/custom",
            json={"definition": _definition()},
        )
        assert missing_csrf.status_code == 403


def test_custom_definition_api_rejects_invalid_definition(tmp_path, monkeypatch):
    database = tmp_path / "custom-definition-invalid.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    reset_runtime_settings()
    initialise_database(database)
    create_user("customadmin", "a-long-admin-password-123", role="admin", database_path=database)

    with TestClient(app, base_url="https://testserver") as client:
        _login(client, "customadmin", "a-long-admin-password-123")
        invalid = _definition()
        invalid["author"] = "not-an-email"
        response = client.post(
            "/api/admin/eggs/custom",
            headers={"X-CSRF-Token": _csrf(client)},
            json={"definition": invalid},
        )
        assert response.status_code == 422
        assert client.get("/api/admin/eggs/custom").json()["definitions"] == []


def test_admin_ui_exposes_safe_custom_definition_authoring():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    markup = (root / "orinoco" / "static" / "index.html").read_text(encoding="utf-8")
    script = (root / "orinoco" / "static" / "app.js").read_text(encoding="utf-8")

    assert 'id="custom-definition-json"' in markup
    assert 'id="custom-definition-template"' in markup
    assert "never executed or imported automatically" in markup
    assert 'fetch("/api/admin/eggs/custom"' in script
    assert "Review and export" in script


def test_admin_ui_uses_branded_game_panel_language():
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    markup = (root / "orinoco" / "static" / "index.html").read_text(encoding="utf-8")
    visible_text = re.sub(r"<[^>]*>", " ", markup)

    assert "Cymru Hosting Game Panel" in visible_text
    assert "Pterodactyl" not in visible_text
    assert "Egg Manager" not in visible_text
    assert "Nests" not in visible_text


def test_admin_setup_queue_can_find_and_link_exact_definition_version():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    script = (root / "orinoco" / "static" / "app.js").read_text(encoding="utf-8")

    assert 'textContent = "Find setup in trusted catalogue"' in script
    assert "openEggManagerForSetupRequest(item.game, item.request_id)" in script
    assert 'textContent = "Link this version to setup request"' in script
    assert '"/api/admin/server-setup-requests/" + encodeURIComponent(eggCatalogueState.requestId) + "/definition"' in script
    assert "version_id: version.id" in script
    assert "sha256: version.sha256" in script
    assert "eggCatalogueState.requestId = null;" in script


def test_setup_definition_link_api_requires_admin_csrf_and_hides_internal_metadata(tmp_path, monkeypatch):
    import hashlib
    import json
    import sqlite3

    from orinoco.egg_catalogue import _ensure_definition_store, validate_egg_definition
    from orinoco.hosting.server_setup_requests import create_customer_request

    database = tmp_path / "setup-definition-link-api.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    reset_runtime_settings()
    initialise_database(database)
    customer = create_user(
        "setupapicustomer", "a-long-customer-password-123", database_path=database,
    )
    create_user("setupapiadmin", "a-long-admin-password-123", role="admin", database_path=database)
    created = create_customer_request(customer.id, game="Minecraft", database_path=database)
    request_id = created["request"]["request_id"]

    definition = validate_egg_definition(_definition())
    encoded = json.dumps(definition, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
    _ensure_definition_store(database)
    with sqlite3.connect(database) as connection:
        connection.execute(
            "INSERT INTO egg_definition_versions "
            "(catalogue_id, egg_name, source_url, upstream_hash, sha256, definition_json, fetched_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            ("42", definition["name"], "https://raw.githubusercontent.com/pterodactyl/eggs/main/test.json",
             "", digest, encoded, "2026-12-25T00:00:00+00:00"),
        )

    with TestClient(app, base_url="https://testserver") as client:
        _login(client, "setupapiadmin", "a-long-admin-password-123")
        endpoint = f"/api/admin/server-setup-requests/{request_id}/definition"
        payload = {"catalogue_id": "42", "version_id": 1, "sha256": digest}
        assert client.post(endpoint, json=payload).status_code == 403

        headers = {"X-CSRF-Token": _csrf(client)}
        invalid = dict(payload, sha256="0" * 64)
        assert client.post(endpoint, headers=headers, json=invalid).status_code == 422

        linked = client.post(endpoint, headers=headers, json=payload)
        assert linked.status_code == 200
        result = linked.json()["request"]
        assert result["internal_status"] == "ready_for_game_panel"
        assert result["definition_version_id"] == 1
        assert result["definition_sha256"] == digest

    with TestClient(app, base_url="https://testserver") as client:
        _login(client, "setupapicustomer", "a-long-customer-password-123")
        visible = client.get("/api/hosting/server-setup-requests").json()["requests"][0]
        assert visible["status"] != "ready_for_game_panel"
        assert "definition_catalogue_id" not in visible
        assert "definition_version_id" not in visible
        assert "definition_sha256" not in visible
