from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient

from orinoco.db import create_user, initialise_database
from orinoco.host_worker.store import create_host_record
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


def _ready_disposable_host(database, admin_id: int, owner_id: int):
    host = create_host_record(
        owner_user_id=owner_id,
        display_name="Disposable reboot acceptance node",
        created_by_user_id=admin_id,
        is_disposable_test=True,
        database_path=database,
    )
    now = datetime.now(UTC)
    with sqlite3.connect(database) as connection:
        connection.execute(
            """
            UPDATE host_worker_hosts
            SET status='paired', worker_id=?, protocol_version=1,
                last_heartbeat_received_at=?, last_heartbeat_observed_at=?,
                last_heartbeat_sequence=1, last_heartbeat_boot_id=?,
                last_heartbeat_worker_version='0.2.0',
                last_heartbeat_service_state='active',
                last_heartbeat_timer_state='active',
                last_heartbeat_self_check='pass'
            WHERE host_id=?
            """,
            (
                "a" * 32,
                now.isoformat(),
                now.isoformat(),
                "11111111-1111-4111-8111-111111111111",
                host["host_id"],
            ),
        )
    return host


def test_admin_can_start_and_check_disposable_vm_reboot_acceptance(tmp_path, monkeypatch):
    database = tmp_path / "orinoco.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    initialise_database(database)
    admin = create_user("rebootadmin", "a-long-admin-password-123", role="admin", database_path=database)
    owner = create_user("rebootowner", "a-long-user-password-456", database_path=database)
    host = _ready_disposable_host(database, admin.id, owner.id)

    with TestClient(app, base_url="https://testserver") as client:
        _sign_in(client, "rebootadmin", "a-long-admin-password-123")
        start = client.post(
            f"/api/admin/host-workers/{host['host_id']}/test-centre/reboot/start",
            headers={"X-CSRF-Token": _csrf(client)},
        )
        assert start.status_code == 200
        assert start.json()["status"] == "pending"
        assert "Orinoco will not reboot it" in start.json()["instructions"]

        waiting = client.post(
            f"/api/admin/host-workers/{host['host_id']}/test-centre/reboot/verify",
            headers={"X-CSRF-Token": _csrf(client)},
        )
        assert waiting.status_code == 200
        assert waiting.json()["status"] == "waiting_for_heartbeat"

        with sqlite3.connect(database) as connection:
            connection.execute(
                """
                UPDATE host_worker_hosts
                SET last_heartbeat_sequence=2,
                    last_heartbeat_boot_id=?,
                    last_heartbeat_received_at=?,
                    last_heartbeat_observed_at=?
                WHERE host_id=?
                """,
                (
                    "22222222-2222-4222-8222-222222222222",
                    datetime.now(UTC).isoformat(),
                    datetime.now(UTC).isoformat(),
                    host["host_id"],
                ),
            )
        passed = client.post(
            f"/api/admin/host-workers/{host['host_id']}/test-centre/reboot/verify",
            headers={"X-CSRF-Token": _csrf(client)},
        )
        assert passed.status_code == 200
        assert passed.json()["status"] == "passed"
        assert passed.json()["verified"] is True


def test_reboot_acceptance_api_requires_admin_and_csrf(tmp_path, monkeypatch):
    database = tmp_path / "orinoco.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    initialise_database(database)
    admin = create_user("rebootadmin", "a-long-admin-password-123", role="admin", database_path=database)
    owner = create_user("rebootowner", "a-long-user-password-456", database_path=database)
    host = _ready_disposable_host(database, admin.id, owner.id)

    with TestClient(app, base_url="https://testserver") as client:
        _sign_in(client, "rebootowner", "a-long-user-password-456")
        forbidden = client.post(
            f"/api/admin/host-workers/{host['host_id']}/test-centre/reboot/start",
            headers={"X-CSRF-Token": _csrf(client)},
        )
        assert forbidden.status_code == 403

    with TestClient(app, base_url="https://testserver") as client:
        _sign_in(client, "rebootadmin", "a-long-admin-password-123")
        csrf_missing = client.post(
            f"/api/admin/host-workers/{host['host_id']}/test-centre/reboot/start"
        )
        assert csrf_missing.status_code == 403
