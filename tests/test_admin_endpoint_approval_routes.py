"""Admin-only API tests for customer game-server endpoint approval requests."""
from fastapi.testclient import TestClient

from orinoco.approvals.policy import OperationClass, OperationIntent
from orinoco.approvals.store import (
    ApprovalStatus,
    create_approval_request,
    get_approval_request,
)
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


def make_endpoint_intent(
    owner_id: int,
    *,
    protocol: str = "minecraft-java-status",
    transport: str = "tcp",
    port: int = 25565,
) -> OperationIntent:
    return OperationIntent(
        requester_id=str(owner_id),
        tenant_id=str(owner_id),
        provider_id="pterodactyl",
        resource_id="srvABC123",
        operation="game_server.endpoint.approve",
        operation_class=OperationClass.REVERSIBLE,
        required_capability="game_server_status",
        payload={
            "protocol": protocol,
            "transport": transport,
            "hostname": "8.8.8.8",
            "port": port,
        },
        policy_version="game-server-endpoint-v1",
    )


def test_admin_can_review_approve_and_revoke_customer_endpoint_request(tmp_path, monkeypatch):
    database = tmp_path / "orinoco.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    initialise_database(database)
    owner = create_user("endpointcustomer", "a-long-customer-password-123", database_path=database)
    admin = create_user("endpointadmin", "a-long-admin-password-123", role="admin", database_path=database)
    request = create_approval_request(
        owner.id,
        make_endpoint_intent(owner.id),
        expires_in_seconds=3600,
        database_path=database,
    )

    with TestClient(app, base_url="https://testserver") as client:
        sign_in(client, "endpointadmin", "a-long-admin-password-123")

        listing = client.get("/api/admin/approvals/game-servers")
        assert listing.status_code == 200
        approvals = listing.json()["approvals"]
        assert len(approvals) == 1
        assert approvals[0]["approval_id"] == request.approval_id
        assert approvals[0]["owner_user_id"] == owner.id
        assert approvals[0]["intent"]["payload"] == {
            "protocol": "minecraft-java-status",
            "transport": "tcp",
            "hostname": "8.8.8.8",
            "port": 25565,
        }

        missing_csrf = client.post(
            f"/api/admin/approvals/game-servers/{request.approval_id}/decision",
            json={"owner_user_id": owner.id, "approve": True},
        )
        assert missing_csrf.status_code == 403

        decision = client.post(
            f"/api/admin/approvals/game-servers/{request.approval_id}/decision",
            headers={"X-CSRF-Token": csrf(client)},
            json={"owner_user_id": owner.id, "approve": True},
        )
        assert decision.status_code == 200
        assert decision.json()["approval"]["status"] == "approved"

        revoke = client.post(
            f"/api/admin/approvals/game-servers/{request.approval_id}/revoke",
            headers={"X-CSRF-Token": csrf(client)},
            json={"owner_user_id": owner.id},
        )
        assert revoke.status_code == 200
        assert revoke.json() == {"revoked": True}

    stored = get_approval_request(request.approval_id, owner.id, database_path=database)
    assert stored.status is ApprovalStatus.REVOKED
    assert stored.decided_by_user_id == admin.id


def test_admin_queue_preserves_bedrock_udp_protocol_details(tmp_path, monkeypatch):
    database = tmp_path / "bedrock-approval-admin.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    initialise_database(database)
    owner = create_user(
        "bedrockapprovalowner",
        "a-long-bedrock-owner-password-123",
        database_path=database,
    )
    create_user(
        "bedrockapprovaladmin",
        "a-long-bedrock-admin-password-123",
        role="admin",
        database_path=database,
    )
    request = create_approval_request(
        owner.id,
        make_endpoint_intent(
            owner.id,
            protocol="raknet-unconnected-ping",
            transport="udp",
            port=19132,
        ),
        database_path=database,
    )

    with TestClient(app, base_url="https://testserver") as client:
        sign_in(client, "bedrockapprovaladmin", "a-long-bedrock-admin-password-123")
        listing = client.get("/api/admin/approvals/game-servers")

    assert listing.status_code == 200
    approval = next(
        item for item in listing.json()["approvals"]
        if item["approval_id"] == request.approval_id
    )
    assert approval["intent"]["payload"] == {
        "protocol": "raknet-unconnected-ping",
        "transport": "udp",
        "hostname": "8.8.8.8",
        "port": 19132,
    }


def test_standard_user_cannot_review_or_decide_endpoint_requests(tmp_path, monkeypatch):
    database = tmp_path / "orinoco.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    initialise_database(database)
    owner = create_user("endpointowner", "a-long-owner-password-123", database_path=database)
    create_user("endpointnormal", "a-long-normal-password-123", database_path=database)
    request = create_approval_request(
        owner.id,
        make_endpoint_intent(owner.id),
        database_path=database,
    )

    with TestClient(app, base_url="https://testserver") as client:
        sign_in(client, "endpointnormal", "a-long-normal-password-123")
        listing = client.get("/api/admin/approvals/game-servers")
        decision = client.post(
            f"/api/admin/approvals/game-servers/{request.approval_id}/decision",
            headers={"X-CSRF-Token": csrf(client)},
            json={"owner_user_id": owner.id, "approve": True},
        )

    assert listing.status_code == 403
    assert decision.status_code == 403
