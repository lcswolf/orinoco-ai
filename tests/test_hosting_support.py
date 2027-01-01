"""Tests for the optional customer-scoped Pterodactyl Client API integration."""

import sqlite3

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from orinoco.db import (
    CURRENT_SCHEMA_VERSION,
    create_user,
    get_hosting_client_credential,
    get_hosting_monitoring_scheduler_stats,
    acquire_hosting_monitoring_capacity_lease,
    release_hosting_monitoring_capacity_lease,
    initialise_database,
    save_hosting_client_credential,
)
from orinoco.main import app
from orinoco.runtime_settings import load_runtime_settings, reset_runtime_settings
from orinoco.approvals.policy import OperationClass, OperationIntent
from orinoco.approvals.store import ApprovalStatus, create_approval_request, get_approval_request



def _seed_customer_credential(user, database):
    """Seed an existing credential directly for route tests; web linking is retired."""
    from orinoco.hosting.credentials import encrypt_client_token

    save_hosting_client_credential(
        user.id,
        "https://panel.example.test",
        encrypt_client_token("ptlc_customer_secret_key_value"),
        database_path=database,
    )

def csrf(client):
    return client.get("/api/auth/csrf").json()["csrf_token"]


def sign_in(client, username, password):
    response = client.post(
        "/api/auth/login",
        headers={"X-CSRF-Token": csrf(client)},
        json={"username": username, "password": password},
    )
    assert response.status_code == 200


@pytest.fixture
def hosting_environment(tmp_path, monkeypatch):
    database = tmp_path / "hosting.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    monkeypatch.setenv("ENABLE_HOSTING_SUPPORT", "true")
    monkeypatch.setenv("ORINOCO_PTERODACTYL_URL", "https://panel.example.test")
    monkeypatch.setenv("ORINOCO_HOSTING_ENCRYPTION_KEY", Fernet.generate_key().decode())
    initialise_database(database)
    return database


def test_hosting_credential_is_encrypted_and_account_scoped(hosting_environment):
    from orinoco.hosting.credentials import decrypt_client_token, encrypt_client_token
    from orinoco.db import save_hosting_client_credential

    database = hosting_environment
    first = create_user("hostingfirst", "a-long-test-password-123", database_path=database)
    second = create_user("hostingsecond", "another-long-password-456", database_path=database)
    encrypted = encrypt_client_token("ptlc_customer_secret_key_value")
    save_hosting_client_credential(
        first.id, "https://panel.example.test", encrypted, database_path=database
    )

    first_record = get_hosting_client_credential(first.id, database_path=database)
    second_record = get_hosting_client_credential(second.id, database_path=database)
    assert first_record is not None
    assert first_record["encrypted_token"] != "ptlc_customer_secret_key_value"
    assert decrypt_client_token(first_record["encrypted_token"]) == "ptlc_customer_secret_key_value"
    assert second_record is None

    with sqlite3.connect(database) as connection:
        stored = connection.execute(
            "SELECT encrypted_token FROM hosting_client_credentials WHERE user_id = ?",
            (first.id,),
        ).fetchone()[0]
    assert "ptlc_customer_secret_key_value" not in stored


def test_customer_can_connect_and_list_only_provider_returned_servers(
    hosting_environment, monkeypatch
):
    import orinoco.hosting.routes as routes

    async def validate(_origin, token):
        assert token == "ptlc_customer_secret_key_value"

    async def list_servers(_origin, token):
        assert token == "ptlc_customer_secret_key_value"
        return [{"identifier": "abc123", "name": "My Minecraft Server", "node": "node-a", "limits": {"memory": 4096}}]

    monkeypatch.setattr(routes, "validate_client_key", validate)
    monkeypatch.setattr(routes, "list_accessible_servers", list_servers)
    user = create_user("hostingcustomer", "a-long-test-password-123", database_path=hosting_environment)
    _seed_customer_credential(user, hosting_environment)

    with TestClient(app, base_url="https://testserver") as client:
        sign_in(client, "hostingcustomer", "a-long-test-password-123")
        servers = client.get("/api/hosting/servers")
        assert servers.status_code == 200
        assert servers.json()["servers"][0]["identifier"] == "abc123"
        assert servers.json()["servers"][0]["name"] == "My Minecraft Server"

        disconnected = client.delete(
            "/api/hosting/connect",
            headers={"X-CSRF-Token": csrf(client)},
        )
        assert disconnected.status_code == 200
        assert disconnected.json() == {"disconnected": True}
        assert client.get("/api/hosting/servers").status_code == 409


def test_hosting_connection_requires_csrf_and_is_disabled_by_default(
    hosting_environment, monkeypatch
):
    create_user("hostingcsrf", "a-long-test-password-123", database_path=hosting_environment)
    with TestClient(app, base_url="https://testserver") as client:
        sign_in(client, "hostingcsrf", "a-long-test-password-123")
        missing_csrf = client.post(
            "/api/hosting/connect",
            json={"client_api_key": "ptlc_customer_secret_key_value"},
        )
        assert missing_csrf.status_code == 403

        monkeypatch.setenv("ENABLE_HOSTING_SUPPORT", "false")
        reset_runtime_settings()
        load_runtime_settings(database_path=hosting_environment)
        disabled = client.post(
            "/api/hosting/connect",
            headers={"X-CSRF-Token": csrf(client)},
            json={"client_api_key": "ptlc_customer_secret_key_value"},
        )
        assert disabled.status_code == 410
        assert "private Discord DM" in disabled.json()["detail"]


def test_hosting_database_migration_adds_customer_credential_table(tmp_path):
    database = tmp_path / "hosting-migration.sqlite3"
    initialise_database(database)
    with sqlite3.connect(database) as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
    assert version == CURRENT_SCHEMA_VERSION
    assert "hosting_client_credentials" in tables


def test_panel_url_must_be_operator_configured_https(monkeypatch):
    from orinoco.hosting.pterodactyl import configured_panel_origin

    monkeypatch.setenv("ORINOCO_PTERODACTYL_URL", "http://panel.example.test")
    reset_runtime_settings()
    with pytest.raises(RuntimeError, match="HTTPS"):
        configured_panel_origin()


def test_server_resources_rechecks_customer_access_before_provider_lookup(
    hosting_environment, monkeypatch
):
    import orinoco.hosting.routes as routes

    async def validate(_origin, token):
        assert token == "ptlc_customer_secret_key_value"

    async def list_servers(_origin, token):
        assert token == "ptlc_customer_secret_key_value"
        return [{"identifier": "allowed123", "name": "Customer server"}]

    async def get_resources(_origin, token, identifier):
        assert token == "ptlc_customer_secret_key_value"
        assert identifier == "allowed123"
        return {
            "current_state": "running",
            "resources": {"memory_bytes": 1024, "cpu_absolute": 12.5, "disk_bytes": 2048},
        }

    monkeypatch.setattr(routes, "validate_client_key", validate)
    monkeypatch.setattr(routes, "list_accessible_servers", list_servers)
    monkeypatch.setattr(routes, "get_server_resources", get_resources)
    monkeypatch.setenv("ENABLE_HOSTING_MONITORING", "true")
    reset_runtime_settings()
    load_runtime_settings(database_path=hosting_environment)
    user = create_user("hostingtelemetry", "a-long-test-password-123", database_path=hosting_environment)
    _seed_customer_credential(user, hosting_environment)

    with TestClient(app, base_url="https://testserver") as client:
        sign_in(client, "hostingtelemetry", "a-long-test-password-123")
        first_capacity = acquire_hosting_monitoring_capacity_lease(
            user.id, "capacityhold1", max_concurrency=2, database_path=hosting_environment
        )
        second_capacity = acquire_hosting_monitoring_capacity_lease(
            user.id, "capacityhold2", max_concurrency=2, database_path=hosting_environment
        )
        assert first_capacity and second_capacity
        busy = client.get("/api/hosting/servers/allowed123/resources")
        assert busy.status_code == 429
        assert release_hosting_monitoring_capacity_lease(
            second_capacity, database_path=hosting_environment
        )

        allowed = client.get("/api/hosting/servers/allowed123/resources")
        assert allowed.status_code == 200
        assert get_hosting_monitoring_scheduler_stats(database_path=hosting_environment)["active_capacity_leases"] == 1
        assert release_hosting_monitoring_capacity_lease(
            first_capacity, database_path=hosting_environment
        )
        assert allowed.json() == {
            "server": {
                "identifier": "allowed123",
                "current_state": "running",
                "resources": {
                    "memory_bytes": 1024,
                    "cpu_absolute": 12.5,
                    "disk_bytes": 2048,
                },
            }
        }

        denied = client.get("/api/hosting/servers/someoneelseserver/resources")
        assert denied.status_code == 404


def test_pterodactyl_resource_identifier_is_restricted():
    import asyncio

    from orinoco.hosting.pterodactyl import PterodactylError, get_server_resources

    with pytest.raises(PterodactylError, match="identifier is invalid"):
        asyncio.run(get_server_resources("https://panel.example.test", "token", "../account"))



def test_pterodactyl_resource_snapshot_sanitises_provider_fields(monkeypatch):
    import asyncio
    import math

    import orinoco.hosting.pterodactyl as adapter

    async def provider_response(_origin, _token, endpoint):
        assert endpoint == "/api/client/servers/allowed123/resources"
        return {
            "attributes": {
                "current_state": {"malformed": "provider-state"},
                "resources": {
                    "memory_bytes": 2048,
                    "cpu_absolute": 17.5,
                    "disk_bytes": True,
                    "network_rx_bytes": math.nan,
                    "network_tx_bytes": math.inf,
                    "uptime": "not-a-number",
                    "unrecognised_field": 999,
                },
            }
        }

    monkeypatch.setattr(adapter, "_request_json", provider_response)
    result = asyncio.run(
        adapter.get_server_resources(
            "https://panel.example.test", "test-token", "allowed123"
        )
    )

    assert result == {
        "current_state": "unknown",
        "resources": {"memory_bytes": 2048, "cpu_absolute": 17.5},
    }

def test_replacing_or_revoking_provider_credential_invalidates_outstanding_approvals(
    hosting_environment,
):
    from orinoco.hosting.credentials import encrypt_client_token
    from orinoco.db import delete_hosting_client_credential

    database = hosting_environment
    owner = create_user("approvalcredential", "a-long-test-password-123", database_path=database)
    intent = OperationIntent(
        requester_id=str(owner.id),
        tenant_id=f"tenant-{owner.id}",
        provider_id="ptero",
        resource_id="server-abc",
        operation="file.write",
        operation_class=OperationClass.REVERSIBLE,
        required_capability="file_write",
        payload={"path": "server.properties", "value": "approved"},
        policy_version="policy-v1",
    )
    request = create_approval_request(owner.id, intent, database_path=database)
    encrypted = encrypt_client_token("ptlc_customer_secret_key_value")
    save_hosting_client_credential(
        owner.id, "https://panel.example.test", encrypted, database_path=database
    )
    invalidated = get_approval_request(request.approval_id, owner.id, database_path=database)
    assert invalidated is not None
    assert invalidated.status is ApprovalStatus.INVALIDATED

    replacement = create_approval_request(
        owner.id,
        OperationIntent(
            requester_id=str(owner.id), tenant_id=f"tenant-{owner.id}",
            provider_id="ptero", resource_id="server-abc", operation="file.write",
            operation_class=OperationClass.REVERSIBLE, required_capability="file_write",
            payload={"path": "server.properties", "value": "new"}, policy_version="policy-v1",
        ),
        database_path=database,
    )
    assert delete_hosting_client_credential(owner.id, database_path=database)
    revoked = get_approval_request(replacement.approval_id, owner.id, database_path=database)
    assert revoked is not None
    assert revoked.status is ApprovalStatus.INVALIDATED


def test_pterodactyl_server_listing_follows_all_bounded_pages(monkeypatch):
    import asyncio

    import orinoco.hosting.pterodactyl as adapter

    calls = []

    async def page(_origin, _token, endpoint):
        calls.append(endpoint)
        page_number = int(endpoint.rsplit("=", 1)[1]) if "&page=" in endpoint else 1
        return {
            "meta": {"pagination": {"total_pages": 3}},
            "data": [{
                "attributes": {
                    "identifier": f"server{page_number}",
                    "name": f"Server {page_number}",
                    "node": "node-a",
                    "limits": {"memory": 4096, "cpu": 25.5, "disk": True},
                }
            }],
        }

    monkeypatch.setattr(adapter, "_request_json", page)
    servers = asyncio.run(adapter.list_accessible_servers(
        "https://panel.example.test", "test-token"
    ))

    assert calls == [
        "/api/client?per_page=100",
        "/api/client?per_page=100&page=2",
        "/api/client?per_page=100&page=3",
    ]
    assert [server["identifier"] for server in servers] == ["server1", "server2", "server3"]
    assert servers[0]["limits"] == {"memory": 4096, "cpu": 25.5}


def test_pterodactyl_server_listing_rejects_unbounded_pagination(monkeypatch):
    import asyncio

    import orinoco.hosting.pterodactyl as adapter
    from orinoco.hosting.pterodactyl import PterodactylError

    async def page(_origin, _token, _endpoint):
        return {
            "meta": {"pagination": {"total_pages": adapter.MAX_SERVER_LIST_PAGES + 1}},
            "data": [],
        }

    monkeypatch.setattr(adapter, "_request_json", page)
    with pytest.raises(PterodactylError, match="more servers"):
        asyncio.run(adapter.list_accessible_servers(
            "https://panel.example.test", "test-token"
        ))


def test_pterodactyl_rate_limit_retains_bounded_retry_after(monkeypatch):
    import asyncio

    import orinoco.hosting.pterodactyl as adapter
    from orinoco.hosting.pterodactyl import PterodactylRateLimitError

    class FakeResponse:
        status_code = 429
        is_redirect = False
        headers = {"Retry-After": "7200"}

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

    class FakeClient:
        def __init__(self, **kwargs):
            assert kwargs["trust_env"] is False
            assert kwargs["follow_redirects"] is False

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        def stream(self, *_args, **_kwargs):
            return FakeResponse()

    monkeypatch.setattr(adapter.httpx, "AsyncClient", FakeClient)
    with pytest.raises(PterodactylRateLimitError) as raised:
        asyncio.run(adapter._request_json(
            "https://panel.example.test", "test-token", "/api/client/account"
        ))

    assert raised.value.retry_after_seconds == 3600


def test_pterodactyl_retry_after_http_date_is_parsed():
    from datetime import datetime, timezone
    from email.utils import format_datetime

    from orinoco.hosting.pterodactyl import _retry_after_seconds

    now = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)
    retry_at = datetime(2026, 12, 5, 12, 0, 45, tzinfo=timezone.utc)
    assert _retry_after_seconds(format_datetime(retry_at, usegmt=True), now=now) == 45
    assert _retry_after_seconds("not-a-date", now=now) is None




def test_monitoring_opt_in_requires_customer_owned_server_and_csrf(
    hosting_environment, monkeypatch
):
    import orinoco.hosting.routes as routes

    async def validate(_origin, _token):
        return None

    async def list_servers(_origin, _token):
        return [{"identifier": "owned123", "name": "My owned server", "node": "node-a", "limits": {}}]

    monkeypatch.setattr(routes, "validate_client_key", validate)
    monkeypatch.setattr(routes, "list_accessible_servers", list_servers)
    monkeypatch.setenv("ENABLE_HOSTING_MONITORING", "true")
    reset_runtime_settings()
    load_runtime_settings(database_path=hosting_environment)
    user = create_user("monitorroute", "a-long-test-password-123", database_path=hosting_environment)
    _seed_customer_credential(user, hosting_environment)

    with TestClient(app, base_url="https://testserver") as client:
        sign_in(client, "monitorroute", "a-long-test-password-123")
        missing_csrf = client.put(
            "/api/hosting/monitoring/owned123",
            json={"interval_seconds": 900},
        )
        assert missing_csrf.status_code == 403

        denied = client.put(
            "/api/hosting/monitoring/notowned",
            headers={"X-CSRF-Token": csrf(client)},
            json={"interval_seconds": 900},
        )
        assert denied.status_code == 404

        opted_in = client.put(
            "/api/hosting/monitoring/owned123",
            headers={"X-CSRF-Token": csrf(client)},
            json={"interval_seconds": 900},
        )
        assert opted_in.status_code == 200
        assert opted_in.json()["subscription"]["enabled"] == 1
        assert opted_in.json()["subscription"]["server_identifier"] == "owned123"

        alerts_enabled = client.put(
            "/api/hosting/monitoring/owned123/notifications",
            headers={"X-CSRF-Token": csrf(client)},
            json={"enabled": True},
        )
        assert alerts_enabled.status_code == 200
        assert alerts_enabled.json() == {"enabled": True}

        from datetime import UTC, datetime, timedelta
        from orinoco.db import claim_due_hosting_monitoring_subscription, complete_hosting_monitoring_check

        for _ in range(2):
            with sqlite3.connect(hosting_environment) as connection:
                connection.execute(
                    "UPDATE hosting_monitoring_subscriptions SET next_due_at = ? WHERE user_id = ? AND server_identifier = ?",
                    ((datetime.now(UTC) - timedelta(seconds=1)).isoformat(), user.id, "owned123"),
                )
            job = claim_due_hosting_monitoring_subscription(database_path=hosting_environment)
            assert job is not None
            assert complete_hosting_monitoring_check(
                user.id,
                "owned123",
                str(job["lease_token"]),
                observed_state="offline",
                success=True,
                next_due_at=datetime.now(UTC) + timedelta(minutes=10),
                database_path=hosting_environment,
            )

        inbox = client.get("/api/hosting/monitoring/notifications")
        assert inbox.status_code == 200
        assert inbox.json()["unread_count"] == 1
        notification_id = inbox.json()["notifications"][0]["notification_id"]
        marked = client.post(
            f"/api/hosting/monitoring/notifications/{notification_id}/read",
            headers={"X-CSRF-Token": csrf(client)},
        )
        assert marked.status_code == 200
        assert marked.json() == {"read": True}

        monkeypatch.setenv("ENABLE_HOSTING_MONITORING", "false")
        reset_runtime_settings()
        load_runtime_settings(database_path=hosting_environment)
        opted_out = client.delete(
            "/api/hosting/monitoring/owned123",
            headers={"X-CSRF-Token": csrf(client)},
        )
        assert opted_out.status_code == 200
        assert opted_out.json() == {"disabled": True}

        assert client.get("/api/hosting/monitoring").json()["subscriptions"][0]["enabled"] == 0



def test_on_demand_panel_rate_limit_pauses_shared_capacity(hosting_environment, monkeypatch):
    import orinoco.hosting.routes as routes
    from orinoco.hosting.pterodactyl import PterodactylRateLimitError

    async def validate(_origin, _token):
        return None

    async def list_servers(_origin, _token):
        return [{"identifier": "ratelimited1", "name": "Rate limited server"}]

    async def get_resources(_origin, _token, _identifier):
        raise PterodactylRateLimitError(120)

    monkeypatch.setattr(routes, "validate_client_key", validate)
    monkeypatch.setattr(routes, "list_accessible_servers", list_servers)
    monkeypatch.setattr(routes, "get_server_resources", get_resources)
    monkeypatch.setenv("ENABLE_HOSTING_MONITORING", "true")
    reset_runtime_settings()
    load_runtime_settings(database_path=hosting_environment)
    user = create_user("hostingratelimit", "a-long-test-password-123", database_path=hosting_environment)
    _seed_customer_credential(user, hosting_environment)

    with TestClient(app, base_url="https://testserver") as client:
        sign_in(client, "hostingratelimit", "a-long-test-password-123")
        limited = client.get("/api/hosting/servers/ratelimited1/resources")
        assert limited.status_code == 503
        assert limited.headers["retry-after"] == "120"
        stats = get_hosting_monitoring_scheduler_stats(database_path=hosting_environment)
        assert stats["provider_retry_after_until"] is not None
        assert acquire_hosting_monitoring_capacity_lease(
            user.id,
            "ratelimited1",
            max_concurrency=2,
            database_path=hosting_environment,
        ) is None



def test_on_demand_refresh_uses_shared_capacity_when_monitoring_module_is_disabled(
    hosting_environment, monkeypatch
):
    import orinoco.hosting.routes as routes

    provider_calls = []

    async def validate(_origin, _token):
        return None

    async def list_servers(_origin, _token):
        provider_calls.append("list_servers")
        return [{"identifier": "manualbudget1", "name": "Customer server"}]

    async def get_resources(_origin, _token, _identifier):
        provider_calls.append("get_resources")
        return {"current_state": "running", "resources": {}}

    monkeypatch.setattr(routes, "validate_client_key", validate)
    monkeypatch.setattr(routes, "list_accessible_servers", list_servers)
    monkeypatch.setattr(routes, "get_server_resources", get_resources)
    monkeypatch.setenv("ENABLE_HOSTING_MONITORING", "false")
    reset_runtime_settings()
    load_runtime_settings(database_path=hosting_environment)
    user = create_user(
        "hostingmanualbudget",
        "a-long-test-password-123",
        database_path=hosting_environment,
    )
    _seed_customer_credential(user, hosting_environment)

    with TestClient(app, base_url="https://testserver") as client:
        sign_in(client, "hostingmanualbudget", "a-long-test-password-123")
        first = acquire_hosting_monitoring_capacity_lease(
            user.id, "heldcapacityone", max_concurrency=2,
            database_path=hosting_environment,
        )
        second = acquire_hosting_monitoring_capacity_lease(
            user.id, "heldcapacitytwo", max_concurrency=2,
            database_path=hosting_environment,
        )
        assert first and second

        response = client.get("/api/hosting/servers/manualbudget1/resources")
        assert response.status_code == 429
        assert response.headers["retry-after"] == "5"
        assert provider_calls == []

        assert release_hosting_monitoring_capacity_lease(
            first, database_path=hosting_environment
        )
        assert release_hosting_monitoring_capacity_lease(
            second, database_path=hosting_environment
        )


def test_pterodactyl_server_inventory_reads_subuser_permissions_from_meta():
    from orinoco.hosting.pterodactyl import _sanitise_server

    result = _sanitise_server({
        "attributes": {
            "identifier": "subuser123",
            "name": "Customer server",
            "node": "node-a",
            "limits": {},
        },
        "meta": {
            "is_server_owner": False,
            "user_permissions": [
                "control.start",
                "control.stop",
                "control.restart",
                "control.kill",
                "file.read",
                "admin.servers.delete",
                42,
            ],
        },
    })
    assert result is not None
    assert result["is_server_owner"] is False
    assert result["permissions"] == [
        "control.restart", "control.start", "control.stop"
    ]


def test_pterodactyl_server_inventory_expands_owner_wildcard_safely():
    from orinoco.hosting.pterodactyl import _sanitise_server

    result = _sanitise_server({
        "attributes": {
            "identifier": "owned123",
            "name": "Customer server",
            "node": "node-a",
            "limits": {},
        },
        "meta": {
            "is_server_owner": True,
            "user_permissions": ["*"],
        },
    })
    assert result is not None
    assert result["is_server_owner"] is True
    assert result["permissions"] == [
        "control.restart", "control.start", "control.stop", "websocket.connect"
    ]


def test_pterodactyl_power_adapter_posts_only_allowlisted_signal(monkeypatch):
    import asyncio

    import orinoco.hosting.pterodactyl as adapter

    calls = []

    class Response:
        status_code = 204
        is_redirect = False
        headers = {}

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def aiter_bytes(self):
            yield b""

    class Client:
        def __init__(self, **kwargs):
            assert kwargs["trust_env"] is False
            assert kwargs["follow_redirects"] is False
            assert kwargs["timeout"].connect == 4.0

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        def stream(self, method, url, **kwargs):
            assert method == "POST"
            calls.append((url, kwargs))
            return Response()

    monkeypatch.setattr(adapter.httpx, "AsyncClient", Client)
    asyncio.run(adapter.send_server_power_signal(
        "https://panel.example.test", "customer-token", "owned123", "restart"
    ))
    assert calls == [(
        "https://panel.example.test/api/client/servers/owned123/power",
        {
            "headers": {
                "Authorization": "Bearer customer-token",
                "Accept": "Application/vnd.pterodactyl.v1+json",
                "Content-Type": "application/json",
            },
            "json": {"signal": "restart"},
        },
    )]


@pytest.mark.parametrize("identifier,signal", [
    ("../account", "start"),
    ("owned123", "kill"),
    ("owned123", "console"),
])
def test_pterodactyl_power_adapter_rejects_untrusted_target_or_signal(identifier, signal):
    import asyncio

    from orinoco.hosting.pterodactyl import PterodactylError, send_server_power_signal

    with pytest.raises(PterodactylError):
        asyncio.run(send_server_power_signal(
            "https://panel.example.test", "customer-token", identifier, signal
        ))


def test_customer_action_history_is_scoped_to_signed_in_account(hosting_environment):
    from orinoco.actions.audit import record_action_event

    database = hosting_environment
    first = create_user("actionowner1", "a-long-test-password-123", database_path=database)
    second = create_user("actionowner2", "another-long-password-456", database_path=database)
    record_action_event(
        operation="pterodactyl.server.restart",
        source="discord_dm",
        status="succeeded",
        actor_user_id=first.id,
        discord_user_id="123456789012345678",
        server_identifier="server001",
        result_summary="Restart request verified.",
        verification_status="verified",
        database_path=database,
    )
    record_action_event(
        operation="pterodactyl.server.stop",
        source="discord_dm",
        status="failed",
        actor_user_id=second.id,
        discord_user_id="223456789012345678",
        server_identifier="server002",
        result_summary="Provider permission was unavailable.",
        database_path=database,
    )

    with TestClient(app, base_url="https://testserver") as client:
        sign_in(client, "actionowner1", "a-long-test-password-123")
        response = client.get("/api/hosting/actions")
        assert response.status_code == 200
        events = response.json()["events"]
        assert len(events) == 1
        assert events[0]["server_identifier"] == "server001"
        assert events[0]["operation"] == "pterodactyl.server.restart"
        assert "actor_user_id" not in events[0]
        assert "discord_user_id" not in events[0]
        assert "approval_id" not in events[0]

        invalid_limit = client.get("/api/hosting/actions?limit=101")
        assert invalid_limit.status_code == 422


def test_pterodactyl_power_adapter_rejects_non_https_panel_origin():
    import asyncio

    from orinoco.hosting.pterodactyl import PterodactylError, send_server_power_signal

    with pytest.raises(PterodactylError, match="HTTPS"):
        asyncio.run(send_server_power_signal(
            "http://panel.example.test", "customer-token", "owned123", "start"
        ))



def test_pterodactyl_server_inventory_grants_owner_controls_when_permission_list_is_omitted():
    from orinoco.hosting.pterodactyl import _sanitise_server

    result = _sanitise_server({
        "attributes": {
            "identifier": "ownerwithoutlist",
            "name": "Customer server",
            "node": "node-a",
            "limits": {},
        },
        "meta": {
            "is_server_owner": True,
        },
    })
    assert result is not None
    assert result["is_server_owner"] is True
    assert result["permissions"] == [
        "control.restart", "control.start", "control.stop", "websocket.connect"
    ]
    assert result["permission_diagnostics"] == {
        "meta_present": True,
        "owner_flag_present": True,
        "owner_flag_value": True,
        "user_permissions_present": False,
        "user_permissions_is_list": False,
        "user_permissions_count": 0,
    }


def test_pterodactyl_server_inventory_does_not_infer_owner_from_missing_permissions():
    from orinoco.hosting.pterodactyl import _sanitise_server

    result = _sanitise_server({
        "attributes": {
            "identifier": "subuserwithoutlist",
            "name": "Customer server",
            "node": "node-a",
            "limits": {},
        },
        "meta": {
            "is_server_owner": False,
        },
    })
    assert result is not None
    assert result["is_server_owner"] is False
    assert result["permissions"] == []


def test_pterodactyl_startup_log_reader_uses_one_allowlisted_bounded_text_file(monkeypatch):
    import asyncio

    import orinoco.hosting.pterodactyl as adapter

    calls = []

    class Response:
        status_code = 200
        is_redirect = False
        headers = {"Content-Type": "text/plain; charset=utf-8"}

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def aiter_bytes(self):
            yield b"Starting minecraft server version 1.21.4\n"
            yield b"x" * (adapter.MAX_SERVER_FILE_READ_BYTES * 2)

    class Client:
        def __init__(self, **kwargs):
            assert kwargs["trust_env"] is False
            assert kwargs["follow_redirects"] is False
            assert kwargs["timeout"].connect == 4.0

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        def stream(self, method, url, **kwargs):
            calls.append((method, url, kwargs))
            return Response()

    async def list_log(_origin, _token, endpoint):
        assert endpoint == "/api/client/servers/owned123/files/list?directory=%2Flogs"
        return {"data": [{
            "attributes": {
                "name": "latest.log",
                "is_file": True,
                "is_symlink": False,
                "mimetype": "text/plain",
                "size": 4096,
            }
        }]}

    monkeypatch.setattr(adapter, "_request_json", list_log)
    monkeypatch.setattr(adapter.httpx, "AsyncClient", Client)
    result = asyncio.run(adapter.get_server_file_contents(
        "https://panel.example.test", "ptlc_test", "owned123", "/logs/latest.log"
    ))

    assert len(result.encode("utf-8")) <= adapter.MAX_SERVER_FILE_READ_BYTES
    assert result.startswith("Starting minecraft server version 1.21.4")
    assert calls == [(
        "GET",
        "https://panel.example.test/api/client/servers/owned123/files/contents",
        {
            "headers": {
                "Authorization": "Bearer ptlc_test",
                "Accept": "text/plain",
            },
            "params": {"file": "/logs/latest.log"},
        },
    )]


def test_pterodactyl_startup_log_reader_rejects_arbitrary_file_paths():
    import asyncio

    from orinoco.hosting.pterodactyl import PterodactylError, get_server_file_contents

    with pytest.raises(PterodactylError, match="not available"):
        asyncio.run(get_server_file_contents(
            "https://panel.example.test", "ptlc_test", "owned123", "/server.properties"
        ))
    with pytest.raises(PterodactylError, match="identifier is invalid"):
        asyncio.run(get_server_file_contents(
            "https://panel.example.test", "ptlc_test", "../other", "/logs/latest.log"
        ))


def test_pterodactyl_startup_log_reader_rejects_non_text_response(monkeypatch):
    import asyncio

    import orinoco.hosting.pterodactyl as adapter
    from orinoco.hosting.pterodactyl import PterodactylError

    class Response:
        status_code = 200
        is_redirect = False
        headers = {"Content-Type": "application/octet-stream"}

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def aiter_bytes(self):
            yield b"not text"

    class Client:
        def __init__(self, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        def stream(self, *_args, **_kwargs):
            return Response()

    async def list_log(_origin, _token, _endpoint):
        return {"data": [{
            "attributes": {
                "name": "latest.log",
                "is_file": True,
                "is_symlink": False,
                "mimetype": "text/plain",
                "size": 128,
            }
        }]}

    monkeypatch.setattr(adapter, "_request_json", list_log)
    monkeypatch.setattr(adapter.httpx, "AsyncClient", Client)
    with pytest.raises(PterodactylError, match="non-text"):
        asyncio.run(adapter.get_server_file_contents(
            "https://panel.example.test", "ptlc_test", "owned123", "/logs/latest.log"
        ))



def test_pterodactyl_startup_log_reader_rejects_symlinks_before_reading(monkeypatch):
    import asyncio

    import orinoco.hosting.pterodactyl as adapter
    from orinoco.hosting.pterodactyl import PterodactylError

    async def list_log(_origin, _token, _endpoint):
        return {"data": [{
            "attributes": {
                "name": "latest.log",
                "is_file": True,
                "is_symlink": True,
                "mimetype": "text/plain",
                "size": 512,
            }
        }]}

    class NoReadClient:
        def __init__(self, **_kwargs):
            raise AssertionError("file contents must not be requested for a symlink")

    monkeypatch.setattr(adapter, "_request_json", list_log)
    monkeypatch.setattr(adapter.httpx, "AsyncClient", NoReadClient)
    with pytest.raises(PterodactylError, match="regular text file"):
        asyncio.run(adapter.get_server_file_contents(
            "https://panel.example.test", "ptlc_test", "owned123", "/logs/latest.log"
        ))



def test_customer_can_explicitly_approve_and_revoke_scoped_diagnostics(
    hosting_environment, monkeypatch
):
    import orinoco.hosting.routes as routes

    async def list_servers(_origin, _token):
        return [{"identifier": "abc123", "name": "My Minecraft Server", "is_server_owner": True}]

    monkeypatch.setattr(routes, "list_accessible_servers", list_servers)
    user = create_user("diagnosticowner", "a-long-test-password-123", database_path=hosting_environment)
    _seed_customer_credential(user, hosting_environment)

    with TestClient(app, base_url="https://testserver") as client:
        sign_in(client, "diagnosticowner", "a-long-test-password-123")
        approved = client.post(
            "/api/hosting/monitoring/abc123/diagnostics/approval",
            headers={"X-CSRF-Token": csrf(client)},
            json={
                "reason": "Investigate repeated startup failures",
                "categories": ["console_excerpt", "host_metrics"],
                "duration_seconds": 3600,
            },
        )
        assert approved.status_code == 201, approved.text
        approval = approved.json()["approval"]
        assert approval["server_identifier"] == "abc123"
        assert set(approval["categories"]) == {"console_excerpt", "host_metrics"}
        assert approved.json()["collection_enabled"] is False

        current = client.get("/api/hosting/monitoring/abc123/diagnostics/approval")
        assert current.status_code == 200
        assert current.json()["approval"]["approval_id"] == approval["approval_id"]

        revoked = client.delete(
            f"/api/hosting/monitoring/abc123/diagnostics/approval/{approval['approval_id']}",
            headers={"X-CSRF-Token": csrf(client)},
        )
        assert revoked.status_code == 200
        assert revoked.json() == {"revoked": True}
        assert client.get("/api/hosting/monitoring/abc123/diagnostics/approval").json() == {
            "approval": None
        }



def test_non_owner_panel_subuser_cannot_approve_diagnostics(hosting_environment, monkeypatch):
    import orinoco.hosting.routes as routes

    async def list_servers(_origin, _token):
        return [{"identifier": "abc123", "name": "Shared server", "is_server_owner": False}]

    monkeypatch.setattr(routes, "list_accessible_servers", list_servers)
    user = create_user("diagnosticsubuser", "a-long-test-password-123", database_path=hosting_environment)
    _seed_customer_credential(user, hosting_environment)

    with TestClient(app, base_url="https://testserver") as client:
        sign_in(client, "diagnosticsubuser", "a-long-test-password-123")
        response = client.post(
            "/api/hosting/monitoring/abc123/diagnostics/approval",
            headers={"X-CSRF-Token": csrf(client)},
            json={
                "reason": "Try to investigate shared server",
                "categories": ["console_excerpt"],
                "duration_seconds": 3600,
            },
        )
        assert response.status_code == 403
        assert "server owner" in response.json()["detail"].lower()
        assert client.get("/api/hosting/monitoring/abc123/diagnostics/approval").json() == {
            "approval": None
        }

def test_staff_can_list_and_revoke_diagnostic_approvals(
    hosting_environment, monkeypatch
):
    from datetime import timedelta
    from orinoco.hosting.adaptive_monitoring import ApprovalActor
    from orinoco.hosting.adaptive_monitoring_store import create_persisted_diagnostic_approval

    owner = create_user("diagnosticcustomer", "a-long-test-password-123", database_path=hosting_environment)
    _seed_customer_credential(owner, hosting_environment)
    from orinoco.db import get_hosting_client_credential
    owner_credential = get_hosting_client_credential(owner.id, database_path=hosting_environment)
    staff = create_user(
        "diagnosticstaff", "another-long-password-456", role="admin",
        database_path=hosting_environment,
    )
    approval = create_persisted_diagnostic_approval(
        tenant_id=owner.id,
        approver_user_id=owner.id,
        actor=ApprovalActor.OWNER,
        expected_panel_origin=owner_credential["panel_origin"],
        expected_encrypted_token=owner_credential["encrypted_token"],
        server_identifier="abc123",
        reason="Customer approved review",
        categories={"console_excerpt"},
        duration=timedelta(hours=1),
        database_path=hosting_environment,
    )

    with TestClient(app, base_url="https://testserver") as client:
        sign_in(client, "diagnosticstaff", "another-long-password-456")
        listed = client.get("/api/admin/diagnostic-approvals")
        assert listed.status_code == 200
        assert listed.json()["approvals"][0]["approval_id"] == approval.approval_id

        revoked = client.delete(
            f"/api/admin/diagnostic-approvals/{approval.approval_id}",
            headers={"X-CSRF-Token": csrf(client)},
        )
        assert revoked.status_code == 200
        assert revoked.json() == {"revoked": True}


def test_pterodactyl_console_credentials_require_exact_server_permission(monkeypatch):
    import asyncio
    import orinoco.hosting.pterodactyl as adapter

    calls = []

    async def servers(_origin, _token):
        return [
            {"identifier": "other123", "permissions": ["websocket.connect"]},
            {"identifier": "owned123", "permissions": ["control.start"]},
        ]

    async def request(_origin, _token, endpoint):
        calls.append(endpoint)
        return {"data": {"socket": "wss://node.example.test/api/servers/uuid/ws", "token": "a" * 32}}

    monkeypatch.setattr(adapter, "list_accessible_servers", servers)
    monkeypatch.setattr(adapter, "_request_json", request)
    with pytest.raises(adapter.PterodactylAuthenticationError, match="console WebSocket permission"):
        asyncio.run(adapter.get_server_websocket_credentials(
            "https://panel.example.test", "ptlc_customer", "owned123"
        ))
    assert calls == []


def test_pterodactyl_console_credentials_are_fresh_and_bound_to_exact_server(monkeypatch):
    import asyncio
    import orinoco.hosting.pterodactyl as adapter

    calls = []

    async def servers(_origin, _token):
        return [{"identifier": "owned123", "permissions": ["websocket.connect"]}]

    async def request(_origin, _token, endpoint):
        calls.append(endpoint)
        return {"data": {"socket": "wss://node.example.test/api/servers/uuid/ws", "token": "a" * 32}}

    monkeypatch.setattr(adapter, "list_accessible_servers", servers)
    monkeypatch.setattr(adapter, "_request_json", request)
    result = asyncio.run(adapter.get_server_websocket_credentials(
        "https://panel.example.test", "ptlc_customer", "owned123"
    ))
    assert result == {
        "socket": "wss://node.example.test/api/servers/uuid/ws",
        "token": "a" * 32,
    }
    assert calls == ["/api/client/servers/owned123/websocket"]


@pytest.mark.parametrize("socket_url", [
    "http://node.example.test/api/servers/uuid/ws",
    "wss://user:pass@node.example.test/api/servers/uuid/ws",
    "wss://node.example.test/api/servers/uuid/ws?token=leak",
    "wss://node.example.test/other",
    "wss://node.example.test:444/api/servers/uuid/ws",
    "wss://[broken/api/servers/uuid/ws",
])
def test_pterodactyl_console_credentials_reject_unsafe_socket_urls(monkeypatch, socket_url):
    import asyncio
    import orinoco.hosting.pterodactyl as adapter

    async def servers(_origin, _token):
        return [{"identifier": "owned123", "permissions": ["websocket.connect"]}]

    async def request(_origin, _token, _endpoint):
        return {"data": {"socket": socket_url, "token": "a" * 32}}

    monkeypatch.setattr(adapter, "list_accessible_servers", servers)
    monkeypatch.setattr(adapter, "_request_json", request)
    with pytest.raises(adapter.PterodactylError, match="invalid console connection"):
        asyncio.run(adapter.get_server_websocket_credentials(
            "https://panel.example.test", "ptlc_customer", "owned123"
        ))


@pytest.mark.parametrize("origin", [
    "http://panel.example.test",
    "https://user:pass@panel.example.test",
    "https://panel.example.test:bad",
    "https://[broken",
    "https://panel.example.test:444",
    "https://panel.example.test/path?query=1",
])
def test_pterodactyl_console_credentials_reject_invalid_panel_origin(monkeypatch, origin):
    import asyncio
    import orinoco.hosting.pterodactyl as adapter

    async def unexpected(*_args):
        raise AssertionError("invalid origin must be rejected before API access")

    monkeypatch.setattr(adapter, "list_accessible_servers", unexpected)
    with pytest.raises(adapter.PterodactylError, match="connection is invalid"):
        asyncio.run(adapter.get_server_websocket_credentials(
            origin, "ptlc_customer", "owned123"
        ))


def test_pterodactyl_console_credentials_reject_non_client_token(monkeypatch):
    import asyncio
    import orinoco.hosting.pterodactyl as adapter

    async def unexpected(*_args):
        raise AssertionError("invalid token must be rejected before API access")

    monkeypatch.setattr(adapter, "list_accessible_servers", unexpected)
    with pytest.raises(adapter.PterodactylError, match="connection is invalid"):
        asyncio.run(adapter.get_server_websocket_credentials(
            "https://panel.example.test", "application-token", "owned123"
        ))


def test_pterodactyl_backup_delete_requires_explicit_customer_confirmation():
    import asyncio
    from orinoco.hosting.pterodactyl import PterodactylError, delete_server_backup

    with pytest.raises(PterodactylError, match="Customer confirmation"):
        asyncio.run(delete_server_backup(
            "https://panel.example.test", "customer-token", "owned123",
            "12345678-1234-1234-1234-123456789abc", customer_confirmed=False,
        ))


def test_pterodactyl_backup_inventory_validates_and_orders_oldest_first(monkeypatch):
    import asyncio
    import orinoco.hosting.pterodactyl as adapter

    async def request(_origin, _token, _identifier, **kwargs):
        assert kwargs == {"method": "GET"}
        return {"data": [
            {"attributes": {
                "uuid": "22345678-1234-1234-1234-123456789abc",
                "name": "newer", "created_at": "2026-12-31T12:00:00Z",
                "bytes": 20, "status": "completed", "is_successful": True,
            }},
            {"attributes": {
                "uuid": "12345678-1234-1234-1234-123456789abc",
                "name": "older", "created_at": "2026-12-30T12:00:00Z",
                "bytes": 10, "status": "completed", "is_successful": True,
            }},
        ]}

    monkeypatch.setattr(adapter, "_request_backup_api", request)
    backups = asyncio.run(adapter.list_server_backups(
        "https://panel.example.test", "customer-token", "owned123"
    ))
    assert [item["name"] for item in backups] == ["older", "newer"]


def test_pterodactyl_backup_delete_calls_only_exact_confirmed_backup(monkeypatch):
    import asyncio
    import orinoco.hosting.pterodactyl as adapter
    calls = []

    async def request(_origin, _token, _identifier, **kwargs):
        calls.append(kwargs)
        return {}

    monkeypatch.setattr(adapter, "_request_backup_api", request)
    asyncio.run(adapter.delete_server_backup(
        "https://panel.example.test", "customer-token", "owned123",
        "12345678-1234-1234-1234-123456789abc", customer_confirmed=True,
    ))
    assert calls == [{
        "method": "DELETE",
        "backup_uuid": "12345678-1234-1234-1234-123456789abc",
    }]
