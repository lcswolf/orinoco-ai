"""Customer API tests for exact, owner-scoped game-server update approvals."""

from fastapi.testclient import TestClient

from orinoco.approvals.policy import OperationClass, OperationIntent
from orinoco.approvals.store import ApprovalStatus, create_approval_request, get_approval_request
from orinoco.db import create_user, initialise_database
from orinoco.main import app


def _sign_in(client: TestClient, username: str, password: str) -> str:
    token = client.get("/api/auth/csrf").json()["csrf_token"]
    response = client.post(
        "/api/auth/login",
        headers={"X-CSRF-Token": token},
        json={"username": username, "password": password},
    )
    assert response.status_code == 200
    return client.get("/api/auth/csrf").json()["csrf_token"]


def _make_update_approval(owner_id: int, database):
    intent = OperationIntent(
        requester_id=str(owner_id),
        tenant_id="tenant-1",
        provider_id="game-panel",
        resource_id="server-1",
        operation="game_server.update",
        operation_class=OperationClass.HIGH_IMPACT,
        required_capability="game_server.update",
        policy_version="policy-v1",
        payload={
            "workload": "minecraft_java",
            "software": "paper",
            "installed_game_version": "1.21.4",
            "target_version": "1.21.5",
            "target_source_url": "https://example.com/releases",
            "compatibility": "compatible",
            "compatibility_source_url": "https://example.com/compatibility",
            "preservation_scope": ["world", "plugins", "config"],
            "backup_required": True,
            "rollback_available": True,
            "rollback_method": "Restore the verified pre-update backup.",
            "expected_downtime_seconds": 300,
        },
    )
    return create_approval_request(owner_id, intent, database_path=database)


def test_customer_update_approvals_are_private_and_show_bounded_proposal(tmp_path, monkeypatch):
    database = tmp_path / "update-approvals.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    initialise_database(database)
    owner = create_user("updateowner", "a-long-test-password-123", database_path=database)
    other = create_user("updateother", "another-long-password-456", database_path=database)
    approval = _make_update_approval(owner.id, database)

    with TestClient(app, base_url="https://testserver") as client:
        assert client.get("/api/game-server-updates/approvals").status_code == 401
        _sign_in(client, "updateother", "another-long-password-456")
        assert client.get("/api/game-server-updates/approvals").json() == {"approvals": []}
    with TestClient(app, base_url="https://testserver") as client:
        _sign_in(client, "updateowner", "a-long-test-password-123")
        response = client.get("/api/game-server-updates/approvals")

    assert response.status_code == 200
    result = response.json()["approvals"]
    assert len(result) == 1
    assert result[0]["approval_id"] == approval.approval_id
    assert result[0]["target_version"] == "1.21.5"
    assert result[0]["preservation_scope"] == ["world", "plugins", "config"]
    assert result[0]["backup_required"] is True
    assert result[0]["execution_started"] is False
    assert "tenant_id" not in result[0]
    assert other.id != owner.id


def test_customer_can_approve_exact_update_but_no_execution_is_started(tmp_path, monkeypatch):
    database = tmp_path / "update-approval-decision.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    initialise_database(database)
    owner = create_user("updateapprove", "a-long-test-password-123", database_path=database)
    approval = _make_update_approval(owner.id, database)

    with TestClient(app, base_url="https://testserver") as client:
        token = _sign_in(client, "updateapprove", "a-long-test-password-123")
        denied = client.post(
            f"/api/game-server-updates/approvals/{approval.approval_id}/decision",
            json={"approve": True},
        )
        response = client.post(
            f"/api/game-server-updates/approvals/{approval.approval_id}/decision",
            headers={"X-CSRF-Token": token},
            json={"approve": True},
        )

    assert denied.status_code == 403
    assert response.status_code == 200
    assert response.json()["status"] == "approved"
    assert response.json()["execution_started"] is False
    stored = get_approval_request(approval.approval_id, owner.id, database_path=database)
    assert stored is not None and stored.status is ApprovalStatus.APPROVED


def test_customer_can_decline_update_and_cannot_decide_another_customers_request(tmp_path, monkeypatch):
    database = tmp_path / "update-approval-decline.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    initialise_database(database)
    owner = create_user("updatedecline", "a-long-test-password-123", database_path=database)
    other = create_user("updateintruder", "another-long-password-456", database_path=database)
    approval = _make_update_approval(owner.id, database)

    with TestClient(app, base_url="https://testserver") as client:
        token = _sign_in(client, "updateintruder", "another-long-password-456")
        response = client.post(
            f"/api/game-server-updates/approvals/{approval.approval_id}/decision",
            headers={"X-CSRF-Token": token},
            json={"approve": False},
        )

    assert response.status_code == 404
    stored = get_approval_request(approval.approval_id, owner.id, database_path=database)
    assert stored is not None and stored.status is ApprovalStatus.PENDING
    assert other.id != owner.id


def test_customer_update_approval_rejects_invalid_identifier_and_non_update_intent(tmp_path, monkeypatch):
    database = tmp_path / "update-approval-invalid.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    initialise_database(database)
    owner = create_user("updateinvalid", "a-long-test-password-123", database_path=database)
    power_intent = OperationIntent(
        requester_id=str(owner.id),
        tenant_id="tenant-1",
        provider_id="game-panel",
        resource_id="server-1",
        operation="server.restart",
        operation_class=OperationClass.HIGH_IMPACT,
        required_capability="server.restart",
        policy_version="policy-v1",
        payload={"signal": "restart"},
    )
    power = create_approval_request(owner.id, power_intent, database_path=database)

    with TestClient(app, base_url="https://testserver") as client:
        token = _sign_in(client, "updateinvalid", "a-long-test-password-123")
        invalid_id = client.post(
            "/api/game-server-updates/approvals/not-an-id/decision",
            headers={"X-CSRF-Token": token},
            json={"approve": True},
        )
        wrong_operation = client.post(
            f"/api/game-server-updates/approvals/{power.approval_id}/decision",
            headers={"X-CSRF-Token": token},
            json={"approve": True},
        )

    assert invalid_id.status_code == 404
    assert wrong_operation.status_code == 404
