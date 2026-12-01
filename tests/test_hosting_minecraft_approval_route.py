"""Authenticated route tests for customer endpoint-approval requests."""
from types import SimpleNamespace

from fastapi.testclient import TestClient

from orinoco.db import create_user, initialise_database
from orinoco.main import app


def csrf(client: TestClient) -> str:
    return client.get("/api/auth/csrf").json()["csrf_token"]


def sign_in(client: TestClient, username: str, password: str) -> None:
    response = client.post(
        "/api/auth/login",
        headers={"X-CSRF-Token": csrf(client)},
        json={"username": username, "password": password},
    )
    assert response.status_code == 200


class FakeResolver:
    def __init__(self):
        self.calls = []

    async def request_endpoint_approval(
        self, server, *, hostname, port, database_path, expires_in_seconds
    ):
        self.calls.append({
            "server": server,
            "hostname": hostname,
            "port": port,
            "database_path": database_path,
            "expires_in_seconds": expires_in_seconds,
        })
        return SimpleNamespace(
            approval_id="approval-test-123",
            status=SimpleNamespace(value="pending"),
            expires_at="2026-12-01T01:00:00+00:00",
        )


def test_authenticated_customer_can_request_approval_for_selected_allocation(
    tmp_path, monkeypatch
):
    from orinoco.hosting import routes

    database = tmp_path / "orinoco.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    monkeypatch.setenv("ENABLE_HOSTING_SUPPORT", "true")
    monkeypatch.setenv("ENABLE_GAME_SERVER_STATUS", "true")
    initialise_database(database)
    user = create_user("minecraftowner", "a-long-customer-password-123", database_path=database)
    resolver = FakeResolver()
    monkeypatch.setattr(
        routes,
        "build_pterodactyl_minecraft_endpoint_resolver",
        lambda **_kwargs: resolver,
    )

    with TestClient(app, base_url="https://testserver") as client:
        sign_in(client, "minecraftowner", "a-long-customer-password-123")
        response = client.post(
            "/api/hosting/servers/srvABC123/minecraft-java-approval",
            headers={"X-CSRF-Token": csrf(client)},
            json={"allocation_ip": "8.8.8.8", "allocation_port": 25565},
        )

    assert response.status_code == 200
    assert response.json()["approval_id"] == "approval-test-123"
    assert response.json()["status"] == "pending"
    assert "No game-server connection was made" in response.json()["message"]
    assert resolver.calls[0]["server"].customer_id == user.id
    assert resolver.calls[0]["server"].server_id == "srvABC123"
    assert resolver.calls[0]["server"].game == "minecraft_java"
    assert resolver.calls[0]["hostname"] == "8.8.8.8"
    assert resolver.calls[0]["port"] == 25565


def test_endpoint_approval_request_requires_csrf_and_operator_flags(
    tmp_path, monkeypatch
):
    from orinoco.hosting import routes

    database = tmp_path / "orinoco.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    monkeypatch.setenv("ENABLE_HOSTING_SUPPORT", "true")
    monkeypatch.setenv("ENABLE_GAME_SERVER_STATUS", "false")
    initialise_database(database)
    create_user("minecraftuser", "a-long-customer-password-123", database_path=database)
    resolver = FakeResolver()
    monkeypatch.setattr(
        routes,
        "build_pterodactyl_minecraft_endpoint_resolver",
        lambda **_kwargs: resolver,
    )

    with TestClient(app, base_url="https://testserver") as client:
        sign_in(client, "minecraftuser", "a-long-customer-password-123")
        no_csrf = client.post(
            "/api/hosting/servers/srvABC123/minecraft-java-approval",
            json={"allocation_ip": "8.8.8.8", "allocation_port": 25565},
        )
        disabled = client.post(
            "/api/hosting/servers/srvABC123/minecraft-java-approval",
            headers={"X-CSRF-Token": csrf(client)},
            json={"allocation_ip": "8.8.8.8", "allocation_port": 25565},
        )

    assert no_csrf.status_code == 403
    assert disabled.status_code == 503
    assert resolver.calls == []
