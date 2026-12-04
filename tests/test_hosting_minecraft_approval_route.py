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



def test_customer_can_list_only_public_allocations_for_owned_server(tmp_path, monkeypatch):
    from orinoco.hosting import routes

    database = tmp_path / "orinoco-allocations.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    monkeypatch.setenv("ENABLE_HOSTING_SUPPORT", "true")
    initialise_database(database)
    create_user("allocationowner", "a-long-customer-password-456", database_path=database)
    monkeypatch.setattr(
        routes,
        "get_hosting_client_credential",
        lambda *_args, **_kwargs: {
            "panel_origin": "https://panel.example.test",
            "encrypted_token": "encrypted",
        },
    )
    monkeypatch.setattr(routes, "decrypt_client_token", lambda _value: "decrypted")
    monkeypatch.setattr(routes, "configured_panel_origin", lambda: "https://panel.example.test")

    async def list_servers(_origin, _token):
        return [{"identifier": "srvABC123"}, {"identifier": "srvOTHER"}]

    async def allocations(_origin, _token, identifier):
        assert identifier == "srvABC123"
        return [
            {"ip": "8.8.8.8", "port": 25565, "is_default": True, "operator_approval_required": True},
            {"ip": "10.0.0.5", "port": 25565, "is_default": False, "operator_approval_required": True},
        ]

    monkeypatch.setattr(routes, "list_accessible_servers", list_servers)
    monkeypatch.setattr(routes, "get_server_allocations", allocations)
    with TestClient(app, base_url="https://testserver") as client:
        sign_in(client, "allocationowner", "a-long-customer-password-456")
        response = client.get("/api/hosting/servers/srvABC123/allocations")

    assert response.status_code == 200
    assert response.json()["allocations"] == [
        {"ip": "8.8.8.8", "port": 25565, "is_default": True, "operator_approval_required": True}
    ]


def test_allocation_listing_rechecks_credential_after_provider_request(tmp_path, monkeypatch):
    from orinoco.hosting import routes

    database = tmp_path / "orinoco-allocations-recheck.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    monkeypatch.setenv("ENABLE_HOSTING_SUPPORT", "true")
    initialise_database(database)
    create_user("allocationowner", "a-long-customer-password-987", database_path=database)
    calls = 0

    def credential(*_args, **_kwargs):
        nonlocal calls
        calls += 1
        token = "encrypted" if calls == 1 else "replaced"
        return {"panel_origin": "https://panel.example.test", "encrypted_token": token}

    monkeypatch.setattr(routes, "get_hosting_client_credential", credential)
    monkeypatch.setattr(routes, "decrypt_client_token", lambda _value: "decrypted")
    monkeypatch.setattr(routes, "configured_panel_origin", lambda: "https://panel.example.test")

    async def list_servers(_origin, _token):
        return [{"identifier": "srvABC123"}]

    async def allocations(_origin, _token, _identifier):
        return [{"ip": "8.8.8.8", "port": 25565, "is_default": True}]

    monkeypatch.setattr(routes, "list_accessible_servers", list_servers)
    monkeypatch.setattr(routes, "get_server_allocations", allocations)
    with TestClient(app, base_url="https://testserver") as client:
        sign_in(client, "allocationowner", "a-long-customer-password-987")
        response = client.get("/api/hosting/servers/srvABC123/allocations")

    assert response.status_code == 409
    assert "connection changed" in response.json()["detail"]


def test_customer_cannot_list_allocations_for_another_account_server(tmp_path, monkeypatch):
    from orinoco.hosting import routes

    database = tmp_path / "orinoco-allocations-owner.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    monkeypatch.setenv("ENABLE_HOSTING_SUPPORT", "true")
    initialise_database(database)
    create_user("allocationowner", "a-long-customer-password-789", database_path=database)
    monkeypatch.setattr(
        routes,
        "get_hosting_client_credential",
        lambda *_args, **_kwargs: {
            "panel_origin": "https://panel.example.test",
            "encrypted_token": "encrypted",
        },
    )
    monkeypatch.setattr(routes, "decrypt_client_token", lambda _value: "decrypted")
    monkeypatch.setattr(routes, "configured_panel_origin", lambda: "https://panel.example.test")

    async def list_servers(_origin, _token):
        return [{"identifier": "srvOWNED"}]

    async def unexpected_allocations(*_args):
        raise AssertionError("allocations must not be fetched for an unowned server")

    monkeypatch.setattr(routes, "list_accessible_servers", list_servers)
    monkeypatch.setattr(routes, "get_server_allocations", unexpected_allocations)
    with TestClient(app, base_url="https://testserver") as client:
        sign_in(client, "allocationowner", "a-long-customer-password-789")
        response = client.get("/api/hosting/servers/srvOTHER/allocations")

    assert response.status_code == 404



def test_authenticated_customer_can_request_bedrock_udp_approval(tmp_path, monkeypatch):
    from orinoco.hosting import routes

    database = tmp_path / "orinoco-bedrock.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    monkeypatch.setenv("ENABLE_HOSTING_SUPPORT", "true")
    monkeypatch.setenv("ENABLE_GAME_SERVER_STATUS", "true")
    initialise_database(database)
    user = create_user("bedrockowner", "a-long-bedrock-password-123", database_path=database)
    resolver = FakeResolver()
    monkeypatch.setattr(
        routes,
        "build_pterodactyl_minecraft_endpoint_resolver",
        lambda **_kwargs: resolver,
    )

    with TestClient(app, base_url="https://testserver") as client:
        sign_in(client, "bedrockowner", "a-long-bedrock-password-123")
        response = client.post(
            "/api/hosting/servers/srvBED123/minecraft-bedrock-approval",
            headers={"X-CSRF-Token": csrf(client)},
            json={"allocation_ip": "8.8.8.8", "allocation_port": 19132},
        )

    assert response.status_code == 200
    assert "Bedrock UDP" in response.json()["message"]
    assert resolver.calls[0]["server"].customer_id == user.id
    assert resolver.calls[0]["server"].server_id == "srvBED123"
    assert resolver.calls[0]["server"].game == "minecraft_bedrock"
    assert resolver.calls[0]["hostname"] == "8.8.8.8"
    assert resolver.calls[0]["port"] == 19132
