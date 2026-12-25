"""Tenant isolation and workflow tests for customer game server setup requests."""
import pytest
from fastapi.testclient import TestClient

from orinoco.db import create_user, initialise_database
from orinoco.main import app


@pytest.fixture
def request_database(tmp_path, monkeypatch):
    database = tmp_path / "server-setup-requests.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    initialise_database(database)
    return database


def _csrf(client):
    return client.get("/api/auth/csrf").json()["csrf_token"]


def _sign_in(client, username, password):
    response = client.post(
        "/api/auth/login",
        headers={"X-CSRF-Token": _csrf(client)},
        json={"username": username, "password": password},
    )
    assert response.status_code == 200


def test_requests_are_deduplicated_per_customer_and_never_shared(request_database):
    from orinoco.hosting.server_setup_requests import create_customer_request, list_customer_requests

    first = create_user("setupcustomer1", "a-long-test-password-123", database_path=request_database)
    second = create_user("setupcustomer2", "another-long-password-456", database_path=request_database)

    created = create_customer_request(
        first.id, game="Minecraft", edition="Java", version="1.21",
        runtime="Java 21", details="Please support Paper.", database_path=request_database,
    )
    duplicate = create_customer_request(
        first.id, game=" minecraft ", edition="JAVA", version="1.21",
        database_path=request_database,
    )
    other_customer = create_customer_request(
        second.id, game="Minecraft", edition="Java", version="1.21",
        database_path=request_database,
    )

    assert created["duplicate"] is False
    assert duplicate["duplicate"] is True
    assert duplicate["request"]["request_id"] == created["request"]["request_id"]
    assert other_customer["duplicate"] is False
    assert other_customer["request"]["request_id"] != created["request"]["request_id"]
    assert len(list_customer_requests(first.id, database_path=request_database)) == 1
    assert len(list_customer_requests(second.id, database_path=request_database)) == 1


def test_admin_private_notes_never_appear_in_customer_view_and_replies_do(request_database):
    from orinoco.hosting.server_setup_requests import (
        add_customer_clarification,
        create_customer_request,
        list_customer_requests,
        update_admin_request,
    )

    customer = create_user("setupcustomer3", "a-long-test-password-123", database_path=request_database)
    result = create_customer_request(
        customer.id, game="Rust", details="Vanilla server.", database_path=request_database,
    )
    request_id = result["request"]["request_id"]

    add_customer_clarification(
        customer.id, request_id, "Linux server build, please.", database_path=request_database,
    )
    update_admin_request(
        request_id,
        status="needs_information",
        admin_notes="Internal review: confirm upstream install method.",
        customer_message="Could you confirm which release branch you need?",
        database_path=request_database,
    )

    update_admin_request(
        request_id,
        status="candidate_review",
        customer_message="Thanks, that gives us what we need.",
        database_path=request_database,
    )
    from orinoco.hosting.server_setup_requests import list_admin_requests
    admin_request = next(
        item for item in list_admin_requests(database_path=request_database)
        if item["request_id"] == request_id
    )
    assert admin_request["admin_notes"] == "Internal review: confirm upstream install method."

    customer_request = list_customer_requests(customer.id, database_path=request_database)[0]
    assert customer_request["status"] == "under_review"
    assert "admin_notes" not in customer_request
    assert [item["body"] for item in customer_request["messages"]] == [
        "Linux server build, please.",
        "Could you confirm which release branch you need?",
        "Thanks, that gives us what we need.",
    ]


def test_customer_cannot_read_or_clarify_another_customers_request(request_database):
    from orinoco.hosting.server_setup_requests import (
        ServerSetupRequestError,
        add_customer_clarification,
        create_customer_request,
        list_customer_requests,
    )

    owner = create_user("setupowner", "a-long-test-password-123", database_path=request_database)
    stranger = create_user("setupstranger", "another-long-password-456", database_path=request_database)
    created = create_customer_request(owner.id, game="Valheim", database_path=request_database)
    request_id = created["request"]["request_id"]

    assert list_customer_requests(stranger.id, database_path=request_database) == []
    with pytest.raises(ServerSetupRequestError, match="could not be found"):
        add_customer_clarification(
            stranger.id, request_id, "Trying to access another request.",
            database_path=request_database,
        )


def test_terminal_request_can_be_reopened_as_a_new_request(request_database):
    from orinoco.hosting.server_setup_requests import create_customer_request, update_admin_request

    customer = create_user("setupterminal", "a-long-test-password-123", database_path=request_database)
    created = create_customer_request(customer.id, game="Terraria", database_path=request_database)
    update_admin_request(
        created["request"]["request_id"], status="declined",
        database_path=request_database,
    )
    reopened = create_customer_request(customer.id, game="Terraria", database_path=request_database)
    assert reopened["duplicate"] is False
    assert reopened["request"]["request_id"] != created["request"]["request_id"]


def test_customer_and_admin_request_routes_enforce_roles_and_csrf(request_database):
    customer = create_user("setuprouteuser", "a-long-test-password-123", database_path=request_database)
    admin = create_user(
        "setuprouteadmin", "another-long-password-456",
        role="admin", database_path=request_database,
    )

    with TestClient(app, base_url="https://testserver") as client:
        _sign_in(client, "setuprouteuser", "a-long-test-password-123")
        payload = {"game": "Minecraft", "edition": "Bedrock", "version": "1.21"}
        denied = client.post("/api/hosting/server-setup-requests", json=payload)
        assert denied.status_code == 403

        created = client.post(
            "/api/hosting/server-setup-requests",
            headers={"X-CSRF-Token": _csrf(client)},
            json=payload,
        )
        assert created.status_code == 201
        request_id = created.json()["request"]["request_id"]
        assert client.get("/api/hosting/server-setup-requests").json()["requests"][0]["request_id"] == request_id
        assert client.get("/api/admin/server-setup-requests").status_code == 403

    with TestClient(app, base_url="https://testserver") as client:
        _sign_in(client, "setuprouteadmin", "another-long-password-456")
        queue = client.get("/api/admin/server-setup-requests")
        assert queue.status_code == 200
        assert queue.json()["requests"][0]["owner_user_id"] == customer.id
        updated = client.patch(
            f"/api/admin/server-setup-requests/{request_id}",
            headers={"X-CSRF-Token": _csrf(client)},
            json={
                "status": "candidate_review",
                "admin_notes": "Internal-only candidate evaluation.",
                "customer_message": "We are reviewing the game server setup.",
            },
        )
        assert updated.status_code == 200

    with TestClient(app, base_url="https://testserver") as client:
        _sign_in(client, "setuprouteuser", "a-long-test-password-123")
        visible = client.get("/api/hosting/server-setup-requests").json()["requests"][0]
        assert visible["messages"][0]["body"] == "We are reviewing the game server setup."
        assert "admin_notes" not in visible


def test_open_request_limit_is_bounded_per_customer(request_database):
    from orinoco.hosting.server_setup_requests import (
        ServerSetupRequestError,
        create_customer_request,
    )

    customer = create_user("setupcapuser", "a-long-test-password-123", database_path=request_database)
    for index in range(20):
        create_customer_request(
            customer.id, game=f"Game {index}", database_path=request_database,
        )
    with pytest.raises(ServerSetupRequestError, match="limit of 20"):
        create_customer_request(customer.id, game="Twenty First Game", database_path=request_database)


def test_terminal_request_cannot_be_reopened_by_admin(request_database):
    from orinoco.hosting.server_setup_requests import (
        ServerSetupRequestError,
        create_customer_request,
        update_admin_request,
    )

    customer = create_user("setupcloseduser", "a-long-test-password-123", database_path=request_database)
    created = create_customer_request(customer.id, game="Factorio", database_path=request_database)
    request_id = created["request"]["request_id"]
    update_admin_request(request_id, status="declined", database_path=request_database)
    with pytest.raises(ServerSetupRequestError, match="cannot be reopened"):
        update_admin_request(request_id, status="candidate_review", database_path=request_database)


def test_customer_ui_uses_cymru_game_panel_branding():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    html = (root / "orinoco" / "static" / "index.html").read_text(encoding="utf-8")
    javascript = (root / "orinoco" / "static" / "app.js").read_text(encoding="utf-8")

    assert "securely connect your Cymru Hosting Game Panel account" in html
    assert "Customer Panel accounts are linked privately in Discord" not in html
    assert "securely connect your Pterodactyl account" not in html
    assert "Could not load your Pterodactyl servers." not in javascript
    assert "No servers were returned for this Pterodactyl account." not in javascript
    assert "Cymru Hosting Game Panel accounts are linked privately in Discord" in javascript


def test_request_cannot_be_marked_available_without_game_panel_verification(request_database):
    from orinoco.hosting.server_setup_requests import (
        ServerSetupRequestError,
        create_customer_request,
        list_customer_requests,
        update_admin_request,
    )

    customer = create_user("setupverifyuser", "a-long-test-password-123", database_path=request_database)
    created = create_customer_request(customer.id, game="Satisfactory", database_path=request_database)
    request_id = created["request"]["request_id"]
    with pytest.raises(ServerSetupRequestError, match="verification note is required"):
        update_admin_request(request_id, status="available", database_path=request_database)

    update_admin_request(
        request_id,
        status="available",
        verification_note="Fresh Game Panel inventory check confirms the requested setup is present.",
        customer_message="Your requested game server setup is now available.",
        database_path=request_database,
    )
    customer_view = list_customer_requests(customer.id, database_path=request_database)[0]
    assert customer_view["status"] == "available"
    assert "verification_note" not in customer_view


def test_customer_discord_and_server_support_copy_uses_game_panel_branding():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    worker = (root / "orinoco" / "discord" / "worker.py").read_text(encoding="utf-8")
    manager = (root / "orinoco" / "discord" / "server_manager.py").read_text(encoding="utf-8")
    actions = (root / "orinoco" / "hosting" / "power_actions.py").read_text(encoding="utf-8")
    provider = (root / "orinoco" / "hosting" / "pterodactyl.py").read_text(encoding="utf-8")

    assert "Link your Pterodactyl account" not in worker
    assert "Link your Cymru Hosting Game Panel account" in worker
    assert "Pterodactyl-hosted service" not in manager
    assert "Cymru Hosting Game Panel service" in manager
    assert "Your Pterodactyl connection" not in actions
    assert "Your Game Panel connection" in actions
    assert "The Pterodactyl Client API key was rejected" not in provider
    assert "The Game Panel Client API key was rejected" in provider


def test_definition_link_is_atomic_and_has_append_only_admin_audit(request_database):
    import hashlib
    import json
    import sqlite3

    from orinoco.egg_catalogue import _ensure_definition_store, validate_egg_definition
    from orinoco.hosting.server_setup_requests import (
        ServerSetupRequestError,
        attach_validated_definition,
        create_customer_request,
        update_admin_request,
    )

    customer = create_user("setupauditcustomer", "a-long-test-password-123", database_path=request_database)
    admin = create_user(
        "setupauditadmin", "another-long-password-456", role="admin", database_path=request_database,
    )
    created = create_customer_request(customer.id, game="Minecraft", database_path=request_database)
    request_id = created["request"]["request_id"]
    definition = validate_egg_definition({
        "name": "Minecraft Test",
        "author": "support@example.invalid",
        "description": "Test definition",
        "startup": "java -jar server.jar",
        "config": {"files": {}, "startup": {}, "logs": {}, "stop": "stop"},
        "scripts": {"installation": {
            "script": "echo install",
            "container": "ghcr.io/example/installers:java",
            "entrypoint": "bash",
        }},
        "docker_images": {"Java 21": "ghcr.io/example/yolks:java_21"},
    })
    encoded = json.dumps(definition, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
    _ensure_definition_store(request_database)
    with sqlite3.connect(request_database) as connection:
        connection.execute(
            "INSERT INTO egg_definition_versions "
            "(catalogue_id, egg_name, source_url, upstream_hash, sha256, definition_json, fetched_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            ("42", definition["name"], "https://raw.githubusercontent.com/pterodactyl/eggs/main/test.json",
             "", digest, encoded, "2026-12-25T00:00:00+00:00"),
        )

    with pytest.raises(ServerSetupRequestError, match="verified administrator"):
        attach_validated_definition(
            request_id, catalogue_id="42", version_id=1, sha256=digest,
            actor_user_id=999999, database_path=request_database,
        )

    linked = attach_validated_definition(
        request_id, catalogue_id="42", version_id=1, sha256=digest,
        actor_user_id=admin.id, database_path=request_database,
    )
    assert linked["internal_status"] == "ready_for_game_panel"
    assert linked["definition_catalogue_id"] == "42"
    assert linked["definition_version_id"] == 1
    assert linked["definition_sha256"] == digest

    with sqlite3.connect(request_database) as connection:
        audit = connection.execute(
            "SELECT actor_user_id, action, catalogue_id, definition_version_id, "
            "definition_sha256, previous_status, new_status "
            "FROM customer_server_setup_definition_audit WHERE request_id=?",
            (request_id,),
        ).fetchone()
        assert audit == (
            admin.id, "definition_attached", "42", 1, digest,
            "submitted", "ready_for_game_panel",
        )
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute(
                "UPDATE customer_server_setup_definition_audit SET new_status='available' WHERE request_id=?",
                (request_id,),
            )
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute(
                "DELETE FROM customer_server_setup_definition_audit WHERE request_id=?",
                (request_id,),
            )

    update_admin_request(request_id, status="cancelled", database_path=request_database)
    with pytest.raises(ServerSetupRequestError, match="Closed requests"):
        attach_validated_definition(
            request_id, catalogue_id="42", version_id=1, sha256=digest,
            actor_user_id=admin.id, database_path=request_database,
        )
    with sqlite3.connect(request_database) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM customer_server_setup_definition_audit WHERE request_id=?",
            (request_id,),
        ).fetchone()[0] == 1
