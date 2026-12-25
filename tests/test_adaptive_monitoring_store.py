from datetime import timedelta

import pytest

from orinoco.db import (
    CURRENT_SCHEMA_VERSION,
    create_user,
    initialise_database,
    save_hosting_client_credential,
    set_user_active,
)
from orinoco.hosting.adaptive_monitoring import ApprovalActor
from orinoco.hosting.adaptive_monitoring_store import (
    create_persisted_diagnostic_approval,
    get_active_diagnostic_approval,
    get_active_staff_diagnostic_authorization,
    revoke_diagnostic_approval,
)


PASSWORD = "a-long-test-password-123"


def setup_users(database):
    initialise_database(database)
    owner = create_user("owner.user", PASSWORD, role="user", database_path=database)
    staff = create_user("staff.admin", PASSWORD, role="admin", database_path=database)
    other = create_user("other.user", PASSWORD, role="user", database_path=database)
    save_hosting_client_credential(
        owner.id,
        "https://panel.example.test",
        "encrypted-owner-token",
        database_path=database,
    )
    return owner, staff, other


def test_owner_approval_is_persisted_and_scoped_to_tenant_server(tmp_path):
    database = tmp_path / "orinoco.sqlite3"
    owner, _, _ = setup_users(database)
    approval = create_persisted_diagnostic_approval(
        tenant_id=owner.id,
        approver_user_id=owner.id,
        actor=ApprovalActor.OWNER,
        expected_panel_origin="https://panel.example.test",
        expected_encrypted_token="encrypted-owner-token",
        server_identifier="server123",
        reason="Investigate startup errors",
        categories={"console_excerpt"},
        duration=timedelta(hours=2),
        database_path=database,
    )
    loaded = get_active_diagnostic_approval(
        tenant_id=owner.id, server_identifier="server123", database_path=database
    )
    assert loaded == approval
    assert get_active_diagnostic_approval(
        tenant_id=owner.id, server_identifier="other123", database_path=database
    ) is None


def test_owner_cannot_approve_for_another_customer(tmp_path):
    database = tmp_path / "orinoco.sqlite3"
    owner, _, other = setup_users(database)
    with pytest.raises(PermissionError, match="customer account owner"):
        create_persisted_diagnostic_approval(
            tenant_id=owner.id,
            approver_user_id=other.id,
            actor=ApprovalActor.OWNER,
            expected_panel_origin="https://panel.example.test",
            expected_encrypted_token="encrypted-owner-token",
            server_identifier="server123",
            reason="Investigate",
            categories={"console_excerpt"},
            duration=timedelta(hours=1),
            database_path=database,
        )


def test_staff_authorisation_requires_active_owner_consent_and_cannot_waive_it(tmp_path):
    database = tmp_path / "orinoco.sqlite3"
    owner, staff, other = setup_users(database)
    with pytest.raises(PermissionError, match="administrator"):
        create_persisted_diagnostic_approval(
            tenant_id=owner.id,
            approver_user_id=other.id,
            actor=ApprovalActor.STAFF,
            server_identifier="server123",
            reason="Support investigation",
            categories={"host_metrics"},
            duration=timedelta(hours=1),
            customer_consent_required=True,
            database_path=database,
        )
    with pytest.raises(PermissionError, match="cannot waive customer consent"):
        create_persisted_diagnostic_approval(
            tenant_id=owner.id,
            approver_user_id=staff.id,
            actor=ApprovalActor.STAFF,
            server_identifier="server123",
            reason="Support investigation",
            categories={"host_metrics"},
            duration=timedelta(hours=1),
            customer_consent_required=False,
            database_path=database,
        )
    with pytest.raises(PermissionError, match="Active customer owner consent"):
        create_persisted_diagnostic_approval(
            tenant_id=owner.id,
            approver_user_id=staff.id,
            actor=ApprovalActor.STAFF,
            server_identifier="server123",
            reason="Support investigation",
            categories={"host_metrics"},
            duration=timedelta(hours=1),
            customer_consent_required=True,
            database_path=database,
        )

    owner_approval = create_persisted_diagnostic_approval(
        tenant_id=owner.id,
        approver_user_id=owner.id,
        actor=ApprovalActor.OWNER,
        expected_panel_origin="https://panel.example.test",
        expected_encrypted_token="encrypted-owner-token",
        server_identifier="server123",
        reason="Owner consent",
        categories={"host_metrics", "console_excerpt"},
        duration=timedelta(days=2),
        database_path=database,
    )
    staff_approval = create_persisted_diagnostic_approval(
        tenant_id=owner.id,
        approver_user_id=staff.id,
        actor=ApprovalActor.STAFF,
        server_identifier="server123",
        reason="Support investigation",
        categories={"host_metrics"},
        duration=timedelta(hours=1),
        customer_consent_required=True,
        database_path=database,
    )
    assert get_active_diagnostic_approval(
        tenant_id=owner.id, server_identifier="server123", database_path=database
    ) == owner_approval
    assert get_active_staff_diagnostic_authorization(
        tenant_id=owner.id, server_identifier="server123", database_path=database
    ) == staff_approval


def test_owner_and_admin_can_revoke_but_other_customer_cannot(tmp_path):
    database = tmp_path / "orinoco.sqlite3"
    owner, staff, other = setup_users(database)
    approval = create_persisted_diagnostic_approval(
        tenant_id=owner.id,
        approver_user_id=owner.id,
        actor=ApprovalActor.OWNER,
        expected_panel_origin="https://panel.example.test",
        expected_encrypted_token="encrypted-owner-token",
        server_identifier="server123",
        reason="Investigate",
        categories={"console_excerpt"},
        duration=timedelta(hours=1),
        database_path=database,
    )
    with pytest.raises(PermissionError, match="Only the customer owner"):
        revoke_diagnostic_approval(
            approval_id=approval.approval_id,
            requester_user_id=other.id,
            database_path=database,
        )
    assert revoke_diagnostic_approval(
        approval_id=approval.approval_id,
        requester_user_id=staff.id,
        database_path=database,
    )
    assert get_active_diagnostic_approval(
        tenant_id=owner.id, server_identifier="server123", database_path=database
    ) is None


def test_expired_approval_is_not_returned(tmp_path):
    database = tmp_path / "orinoco.sqlite3"
    owner, _, _ = setup_users(database)
    approval = create_persisted_diagnostic_approval(
        tenant_id=owner.id,
        approver_user_id=owner.id,
        actor=ApprovalActor.OWNER,
        expected_panel_origin="https://panel.example.test",
        expected_encrypted_token="encrypted-owner-token",
        server_identifier="server123",
        reason="Investigate",
        categories={"console_excerpt"},
        duration=timedelta(hours=1),
        database_path=database,
    )
    from datetime import UTC, datetime
    assert get_active_diagnostic_approval(
        tenant_id=owner.id,
        server_identifier="server123",
        now=datetime.now(UTC) + timedelta(hours=2),
        database_path=database,
    ) is None



def test_lookup_revalidates_active_owner_and_staff_roles(tmp_path):
    import sqlite3

    database = tmp_path / "orinoco.sqlite3"
    owner, staff, _ = setup_users(database)
    create_persisted_diagnostic_approval(
        tenant_id=owner.id,
        approver_user_id=owner.id,
        actor=ApprovalActor.OWNER,
        expected_panel_origin="https://panel.example.test",
        expected_encrypted_token="encrypted-owner-token",
        server_identifier="server456",
        reason="Owner consent",
        categories={"host_metrics"},
        duration=timedelta(days=1),
        database_path=database,
    )
    create_persisted_diagnostic_approval(
        tenant_id=owner.id,
        approver_user_id=staff.id,
        actor=ApprovalActor.STAFF,
        server_identifier="server456",
        reason="Staff-authorised investigation",
        categories={"host_metrics"},
        duration=timedelta(hours=1),
        customer_consent_required=True,
        database_path=database,
    )
    with sqlite3.connect(database) as connection:
        connection.execute("UPDATE users SET role = 'user' WHERE id = ?", (staff.id,))
    assert get_active_staff_diagnostic_authorization(
        tenant_id=owner.id, server_identifier="server456", database_path=database
    ) is None
    assert get_active_diagnostic_approval(
        tenant_id=owner.id, server_identifier="server456", database_path=database
    ) is not None


def test_replacement_approval_revokes_previous_grant_without_resurrection(tmp_path):
    database = tmp_path / "orinoco.sqlite3"
    owner, _, _ = setup_users(database)
    first = create_persisted_diagnostic_approval(
        tenant_id=owner.id,
        approver_user_id=owner.id,
        actor=ApprovalActor.OWNER,
        expected_panel_origin="https://panel.example.test",
        expected_encrypted_token="encrypted-owner-token",
        server_identifier="server123",
        reason="First approval",
        categories={"console_excerpt"},
        duration=timedelta(days=1),
        database_path=database,
    )
    second = create_persisted_diagnostic_approval(
        tenant_id=owner.id,
        approver_user_id=owner.id,
        actor=ApprovalActor.OWNER,
        expected_panel_origin="https://panel.example.test",
        expected_encrypted_token="encrypted-owner-token",
        server_identifier="server123",
        reason="Replacement approval",
        categories={"host_metrics"},
        duration=timedelta(days=1),
        database_path=database,
    )
    active = get_active_diagnostic_approval(
        tenant_id=owner.id, server_identifier="server123", database_path=database
    )
    assert active == second
    assert revoke_diagnostic_approval(
        approval_id=second.approval_id,
        requester_user_id=owner.id,
        database_path=database,
    )
    assert get_active_diagnostic_approval(
        tenant_id=owner.id, server_identifier="server123", database_path=database
    ) is None
    assert first.approval_id != second.approval_id



def test_schema_v30_migrates_additively_to_diagnostic_approvals(tmp_path):
    import sqlite3

    database = tmp_path / "orinoco.sqlite3"
    initialise_database(database)
    with sqlite3.connect(database) as connection:
        connection.execute("PRAGMA user_version = 30")
    initialise_database(database)
    with sqlite3.connect(database) as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        columns = {
            row[1]
            for row in connection.execute("PRAGMA table_info(hosting_diagnostic_approvals)")
        }
    assert version == CURRENT_SCHEMA_VERSION
    assert {
        "approval_id", "tenant_user_id", "server_identifier", "actor_type",
        "approver_user_id", "categories_json", "expires_at", "revoked_at",
    } <= columns


def test_corrupt_persisted_categories_fail_closed(tmp_path):
    import sqlite3

    database = tmp_path / "orinoco.sqlite3"
    owner, _, _ = setup_users(database)
    approval = create_persisted_diagnostic_approval(
        tenant_id=owner.id,
        approver_user_id=owner.id,
        actor=ApprovalActor.OWNER,
        expected_panel_origin="https://panel.example.test",
        expected_encrypted_token="encrypted-owner-token",
        server_identifier="server123",
        reason="Investigate",
        categories={"console_excerpt"},
        duration=timedelta(hours=1),
        database_path=database,
    )
    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE hosting_diagnostic_approvals SET categories_json = ? WHERE approval_id = ?",
            ('["not-an-allowed-category"]', approval.approval_id),
        )
    assert get_active_diagnostic_approval(
        tenant_id=owner.id, server_identifier="server123", database_path=database
    ) is None


def test_account_deactivation_revokes_diagnostic_approval_permanently(tmp_path):
    database = tmp_path / "orinoco.sqlite3"
    owner, _, _ = setup_users(database)
    approval = create_persisted_diagnostic_approval(
        tenant_id=owner.id,
        approver_user_id=owner.id,
        actor=ApprovalActor.OWNER,
        expected_panel_origin="https://panel.example.test",
        expected_encrypted_token="encrypted-owner-token",
        server_identifier="server123",
        reason="Investigate startup errors",
        categories={"console_excerpt"},
        duration=timedelta(hours=2),
        database_path=database,
    )

    assert set_user_active(owner.id, False, database_path=database)
    assert set_user_active(owner.id, True, database_path=database)
    assert get_active_diagnostic_approval(
        tenant_id=owner.id,
        server_identifier="server123",
        database_path=database,
    ) is None


def test_panel_credential_rotation_revokes_diagnostic_approval(tmp_path):
    database = tmp_path / "orinoco.sqlite3"
    owner, _, _ = setup_users(database)
    create_persisted_diagnostic_approval(
        tenant_id=owner.id,
        approver_user_id=owner.id,
        actor=ApprovalActor.OWNER,
        expected_panel_origin="https://panel.example.test",
        expected_encrypted_token="encrypted-owner-token",
        server_identifier="server123",
        reason="Investigate startup errors",
        categories={"console_excerpt"},
        duration=timedelta(hours=2),
        database_path=database,
    )

    save_hosting_client_credential(
        owner.id,
        "https://panel.example.test",
        "encrypted-rotated-token",
        database_path=database,
    )
    assert get_active_diagnostic_approval(
        tenant_id=owner.id,
        server_identifier="server123",
        database_path=database,
    ) is None

def test_stale_panel_credential_cannot_create_owner_diagnostic_approval(tmp_path):
    database = tmp_path / "orinoco.sqlite3"
    owner, _, _ = setup_users(database)
    save_hosting_client_credential(
        owner.id,
        "https://panel.example.test",
        "encrypted-new-token",
        database_path=database,
    )

    with pytest.raises(PermissionError, match="active Game Panel credential changed"):
        create_persisted_diagnostic_approval(
            tenant_id=owner.id,
            approver_user_id=owner.id,
            actor=ApprovalActor.OWNER,
            expected_panel_origin="https://panel.example.test",
            expected_encrypted_token="encrypted-owner-token",
            server_identifier="server123",
            reason="Investigate startup errors",
            categories={"console_excerpt"},
            duration=timedelta(hours=2),
            database_path=database,
        )

def test_owner_revocation_also_revokes_staff_authorisation(tmp_path):
    database = tmp_path / "orinoco.sqlite3"
    owner, staff, _ = setup_users(database)
    owner_approval = create_persisted_diagnostic_approval(
        tenant_id=owner.id,
        approver_user_id=owner.id,
        actor=ApprovalActor.OWNER,
        expected_panel_origin="https://panel.example.test",
        expected_encrypted_token="encrypted-owner-token",
        server_identifier="server123",
        reason="Owner consent",
        categories={"host_metrics"},
        duration=timedelta(days=2),
        database_path=database,
    )
    create_persisted_diagnostic_approval(
        tenant_id=owner.id,
        approver_user_id=staff.id,
        actor=ApprovalActor.STAFF,
        server_identifier="server123",
        reason="Staff authorisation",
        categories={"host_metrics"},
        duration=timedelta(hours=1),
        customer_consent_required=True,
        database_path=database,
    )
    assert get_active_staff_diagnostic_authorization(
        tenant_id=owner.id, server_identifier="server123", database_path=database
    ) is not None

    assert revoke_diagnostic_approval(
        approval_id=owner_approval.approval_id,
        requester_user_id=owner.id,
        database_path=database,
    )
    assert get_active_diagnostic_approval(
        tenant_id=owner.id, server_identifier="server123", database_path=database
    ) is None
    assert get_active_staff_diagnostic_authorization(
        tenant_id=owner.id, server_identifier="server123", database_path=database
    ) is None

