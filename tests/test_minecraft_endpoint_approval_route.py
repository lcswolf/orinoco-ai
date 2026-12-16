"""Authenticated customer API tests for requesting Minecraft endpoint approval."""
from types import SimpleNamespace

from fastapi.testclient import TestClient

from orinoco.db import create_user, initialise_database
from orinoco.main import app


def csrf(client):
    return client.get("/api/auth/csrf").json()["csrf_token"]


def sign_in(client, username, password):
    response = client.post(
        "/api/auth/login",
        headers={"X-CSRF-Token": csrf(client)},
        json={"username": username, "password": password},
    )
    assert response.status_code == 200


def test_customer_can_request_approval_only_for_their_authenticated_account(
    tmp_path, monkeypatch
):
    database = tmp_path / "minecraft-approval-route.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    monkeypatch.setenv("ENABLE_HOSTING_SUPPORT", "true")
    monkeypatch.setenv("ENABLE_GAME_SERVER_STATUS", "true")
    initialise_database(database)
    owner = create_user(
        "minecraftcustomer",
        "a-long-customer-password-123",
        database_path=database,
    )
    calls = []

    class FakeResolver:
        async def request_endpoint_approval(
            self, server, *, hostname, port, database_path, expires_in_seconds
        ):
            calls.append((server, hostname, port, database_path, expires_in_seconds))
            return SimpleNamespace(
                approval_id="approval-123",
                status=SimpleNamespace(value="pending"),
                expires_at="2026-12-01T23:00:00+00:00",
            )

    import orinoco.hosting.routes as routes
    monkeypatch.setattr(
        routes,
        "build_pterodactyl_minecraft_endpoint_resolver",
        lambda *, database_path: FakeResolver(),
    )

    with TestClient(app, base_url="https://testserver") as client:
        sign_in(client, "minecraftcustomer", "a-long-customer-password-123")
        response = client.post(
            "/api/hosting/servers/srvABC123/minecraft-java-approval",
            headers={"X-CSRF-Token": csrf(client)},
            json={"allocation_ip": "8.8.8.8", "allocation_port": 25565},
        )

    assert response.status_code == 200
    assert response.json()["approval_id"] == "approval-123"
    assert "No game-server connection was made" in response.json()["message"]
    assert len(calls) == 1
    server, hostname, port, path, expiry = calls[0]
    assert server.customer_id == owner.id
    assert server.server_id == "srvABC123"
    assert server.game == "minecraft_java"
    assert (hostname, port, path, expiry) == ("8.8.8.8", 25565, database, 3600)


def test_customer_can_request_bedrock_udp_approval_for_their_own_server(
    tmp_path, monkeypatch
):
    database = tmp_path / "minecraft-bedrock-approval.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    monkeypatch.setenv("ENABLE_HOSTING_SUPPORT", "true")
    monkeypatch.setenv("ENABLE_GAME_SERVER_STATUS", "true")
    initialise_database(database)
    owner = create_user(
        "bedrockcustomer",
        "a-long-customer-password-456",
        database_path=database,
    )
    calls = []

    class FakeResolver:
        async def request_endpoint_approval(
            self, server, *, hostname, port, database_path, expires_in_seconds
        ):
            calls.append((server, hostname, port, database_path, expires_in_seconds))
            return SimpleNamespace(
                approval_id="bedrock-approval-123",
                status=SimpleNamespace(value="pending"),
                expires_at="2026-12-01T23:00:00+00:00",
            )

    import orinoco.hosting.routes as routes
    monkeypatch.setattr(
        routes,
        "build_pterodactyl_minecraft_endpoint_resolver",
        lambda *, database_path: FakeResolver(),
    )

    with TestClient(app, base_url="https://testserver") as client:
        sign_in(client, "bedrockcustomer", "a-long-customer-password-456")
        response = client.post(
            "/api/hosting/servers/srvBedrock1/minecraft-bedrock-approval",
            headers={"X-CSRF-Token": csrf(client)},
            json={"allocation_ip": "8.8.8.8", "allocation_port": 19132},
        )

    assert response.status_code == 200
    assert response.json()["approval_id"] == "bedrock-approval-123"
    assert "No game-server connection was made" in response.json()["message"]
    assert len(calls) == 1
    server, hostname, port, path, expiry = calls[0]
    assert server.customer_id == owner.id
    assert server.server_id == "srvBedrock1"
    assert server.game == "minecraft_bedrock"
    assert (hostname, port, path, expiry) == (
        "8.8.8.8", 19132, database, 3600
    )


def test_customer_endpoint_approval_request_requires_csrf_and_operator_flags(
    tmp_path, monkeypatch
):
    database = tmp_path / "minecraft-approval-disabled.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    monkeypatch.setenv("ENABLE_HOSTING_SUPPORT", "true")
    monkeypatch.setenv("ENABLE_GAME_SERVER_STATUS", "false")
    initialise_database(database)
    create_user(
        "minecraftdisabled",
        "a-long-customer-password-123",
        database_path=database,
    )
    import orinoco.hosting.routes as routes

    def unexpected_builder(**_kwargs):
        raise AssertionError("resolver must not be built while the feature is disabled")

    monkeypatch.setattr(
        routes,
        "build_pterodactyl_minecraft_endpoint_resolver",
        unexpected_builder,
    )

    with TestClient(app, base_url="https://testserver") as client:
        sign_in(client, "minecraftdisabled", "a-long-customer-password-123")
        missing_csrf = client.post(
            "/api/hosting/servers/srvABC123/minecraft-java-approval",
            json={"allocation_ip": "8.8.8.8", "allocation_port": 25565},
        )
        disabled = client.post(
            "/api/hosting/servers/srvABC123/minecraft-java-approval",
            headers={"X-CSRF-Token": csrf(client)},
            json={"allocation_ip": "8.8.8.8", "allocation_port": 25565},
        )

    assert missing_csrf.status_code == 403
    assert disabled.status_code == 503


def test_customer_can_request_rust_a2s_udp_approval_for_their_own_server(
    tmp_path, monkeypatch
):
    database = tmp_path / "rust-a2s-approval.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    monkeypatch.setenv("ENABLE_HOSTING_SUPPORT", "true")
    monkeypatch.setenv("ENABLE_GAME_SERVER_STATUS", "true")
    initialise_database(database)
    owner = create_user(
        "rustcustomer",
        "a-long-customer-password-789",
        database_path=database,
    )
    calls = []

    class FakeResolver:
        async def request_endpoint_approval(
            self, server, *, hostname, port, database_path, expires_in_seconds
        ):
            calls.append((server, hostname, port, database_path, expires_in_seconds))
            return SimpleNamespace(
                approval_id="rust-a2s-approval-123",
                status=SimpleNamespace(value="pending"),
                expires_at="2026-12-01T23:00:00+00:00",
            )

    import orinoco.hosting.routes as routes
    monkeypatch.setattr(
        routes,
        "build_pterodactyl_game_server_endpoint_resolver",
        lambda *, database_path: FakeResolver(),
    )

    with TestClient(app, base_url="https://testserver") as client:
        sign_in(client, "rustcustomer", "a-long-customer-password-789")
        response = client.post(
            "/api/hosting/servers/srvRust123/rust-a2s-approval",
            headers={"X-CSRF-Token": csrf(client)},
            json={"allocation_ip": "8.8.8.8", "allocation_port": 28015},
        )

    assert response.status_code == 200
    assert response.json()["approval_id"] == "rust-a2s-approval-123"
    assert "No game-server connection was made" in response.json()["message"]
    assert len(calls) == 1
    server, hostname, port, path, expiry = calls[0]
    assert server.customer_id == owner.id
    assert server.server_id == "srvRust123"
    assert server.game == "rust"
    assert (hostname, port, path, expiry) == (
        "8.8.8.8", 28015, database, 3600
    )
