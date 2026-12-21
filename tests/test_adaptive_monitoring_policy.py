from datetime import UTC, datetime, timedelta

import pytest

from orinoco.hosting.adaptive_monitoring import (
    ApprovalActor,
    DiagnosticApproval,
    MonitoringState,
    Observation,
    assess_observations,
    create_diagnostic_approval,
    diagnostic_collection_allowed,
    monitoring_profile,
    recovery_state,
)


NOW = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)


def test_baseline_and_proactive_profiles_match_policy_defaults():
    assert monitoring_profile(proactive_enabled=False).heartbeat_interval_seconds == 300
    assert monitoring_profile(proactive_enabled=False).retention_days == 7
    assert monitoring_profile(proactive_enabled=True).heartbeat_interval_seconds == 60
    assert monitoring_profile(proactive_enabled=True).retention_days == 3


def test_one_failed_ping_is_not_enough_to_raise_incident():
    result = assess_observations(
        [Observation("game_probe", False, NOW)],
        now=NOW,
    )
    assert result.state is MonitoringState.STABLE
    assert result.reason == "insufficient_evidence"


def test_two_independent_unhealthy_sources_raise_suspected_incident():
    result = assess_observations(
        [
            Observation("game_probe", False, NOW),
            Observation("panel_status", False, NOW),
        ],
        now=NOW,
    )
    assert result.state is MonitoringState.SUSPECTED
    assert result.unhealthy_sources == ("game_probe", "panel_status")


def test_explicit_critical_signal_can_raise_incident_alone():
    result = assess_observations(
        [Observation("container_oom", False, NOW, critical=True)],
        now=NOW,
    )
    assert result.state is MonitoringState.SUSPECTED
    assert result.reason == "critical_signal"


def test_stale_and_unknown_sources_do_not_count_as_unhealthy():
    result = assess_observations(
        [
            Observation("game_probe", False, NOW - timedelta(minutes=20)),
            Observation("panel_status", None, NOW),
        ],
        now=NOW,
    )
    assert result.state is MonitoringState.STABLE
    assert result.unhealthy_sources == ()
    assert set(result.unknown_sources) == {"game_probe", "panel_status"}


def test_duplicate_observations_from_one_source_count_once():
    result = assess_observations(
        [
            Observation("game_probe", False, NOW - timedelta(seconds=5)),
            Observation("game_probe", False, NOW),
        ],
        now=NOW,
    )
    assert result.state is MonitoringState.STABLE


def test_owner_can_approve_scoped_diagnostics_for_up_to_seven_days():
    approval = create_diagnostic_approval(
        tenant_id=7,
        server_identifier="server123",
        actor=ApprovalActor.OWNER,
        approver_id="discord:123456789",
        reason="Investigate repeated startup failures",
        categories={"console_excerpt", "container_readonly"},
        approved_at=NOW,
        duration=timedelta(days=7),
        approval_id="approval-1",
    )
    assert approval.expires_at == NOW + timedelta(days=7)
    assert diagnostic_collection_allowed(
        approval,
        tenant_id=7,
        server_identifier="server123",
        category="console_excerpt",
        now=NOW + timedelta(days=1),
    )


def test_staff_authorisation_cannot_waive_customer_consent():
    with pytest.raises(PermissionError, match="cannot waive customer consent"):
        create_diagnostic_approval(
            tenant_id=7,
            server_identifier="server123",
            actor=ApprovalActor.STAFF,
            approver_id="staff:42",
            reason="Support investigation",
            categories={"host_metrics"},
            approved_at=NOW,
            duration=timedelta(hours=2),
            approval_id="approval-staff-blocked",
            customer_consent_required=False,
        )


def test_staff_authorisation_needs_matching_owner_consent_to_allow_collection():
    owner = create_diagnostic_approval(
        tenant_id=7,
        server_identifier="server123",
        actor=ApprovalActor.OWNER,
        approver_id="user:7",
        reason="Customer consent",
        categories={"host_metrics", "console_excerpt"},
        approved_at=NOW,
        duration=timedelta(days=2),
        approval_id="approval-owner",
    )
    staff = create_diagnostic_approval(
        tenant_id=7,
        server_identifier="server123",
        actor=ApprovalActor.STAFF,
        approver_id="staff:42",
        reason="Support escalation",
        categories={"host_metrics"},
        approved_at=NOW,
        duration=timedelta(hours=2),
        approval_id="approval-staff",
        customer_consent_required=True,
    )
    stale_staff = create_diagnostic_approval(
        tenant_id=7,
        server_identifier="server123",
        actor=ApprovalActor.STAFF,
        approver_id="staff:42",
        reason="Stale staff authorisation",
        categories={"host_metrics"},
        approved_at=NOW - timedelta(hours=1),
        duration=timedelta(hours=2),
        approval_id="approval-staff-stale",
        customer_consent_required=True,
    )
    common = {
        "tenant_id": 7,
        "server_identifier": "server123",
        "category": "host_metrics",
        "now": NOW + timedelta(minutes=30),
    }
    assert not diagnostic_collection_allowed(staff, **common)
    assert not diagnostic_collection_allowed(
        owner,
        staff_authorization=stale_staff,
        require_staff_authorization=True,
        **common,
    )
    assert not diagnostic_collection_allowed(
        owner, require_staff_authorization=True, **common
    )
    assert diagnostic_collection_allowed(
        owner,
        staff_authorization=staff,
        require_staff_authorization=True,
        **common,
    )
    assert not diagnostic_collection_allowed(
        owner,
        staff_authorization=staff,
        require_staff_authorization=True,
        category="console_excerpt",
        tenant_id=7,
        server_identifier="server123",
        now=NOW + timedelta(minutes=30),
    )


@pytest.mark.parametrize("duration", [timedelta(0), timedelta(days=7, seconds=1)])
def test_approval_rejects_invalid_or_overlong_duration(duration):
    with pytest.raises(ValueError):
        create_diagnostic_approval(
            tenant_id=7,
            server_identifier="server123",
            actor=ApprovalActor.OWNER,
            approver_id="discord:123456789",
            reason="Investigate",
            categories={"console_excerpt"},
            approved_at=NOW,
            duration=duration,
            approval_id="approval-invalid",
        )


def test_approval_rejects_unknown_categories_and_bad_server_ids():
    with pytest.raises(ValueError):
        create_diagnostic_approval(
            tenant_id=7,
            server_identifier="server123",
            actor=ApprovalActor.OWNER,
            approver_id="discord:123456789",
            reason="Investigate",
            categories={"arbitrary_filesystem"},
            approved_at=NOW,
            duration=timedelta(hours=1),
            approval_id="approval-invalid-category",
        )
    with pytest.raises(ValueError):
        create_diagnostic_approval(
            tenant_id=7,
            server_identifier="../other-tenant",
            actor=ApprovalActor.OWNER,
            approver_id="discord:123456789",
            reason="Investigate",
            categories={"console_excerpt"},
            approved_at=NOW,
            duration=timedelta(hours=1),
            approval_id="approval-invalid-server",
        )


def test_collection_fails_closed_for_wrong_tenant_server_category_expiry_or_pressure():
    approval = create_diagnostic_approval(
        tenant_id=7,
        server_identifier="server123",
        actor=ApprovalActor.OWNER,
        approver_id="discord:123456789",
        reason="Investigate",
        categories={"console_excerpt"},
        approved_at=NOW,
        duration=timedelta(hours=1),
        approval_id="approval-scope",
    )
    common = {"category": "console_excerpt", "now": NOW + timedelta(minutes=10)}
    assert not diagnostic_collection_allowed(approval, tenant_id=8, server_identifier="server123", **common)
    assert not diagnostic_collection_allowed(approval, tenant_id=7, server_identifier="server999", **common)
    assert not diagnostic_collection_allowed(approval, tenant_id=7, server_identifier="server123", category="host_metrics", now=common["now"])
    assert not diagnostic_collection_allowed(approval, tenant_id=7, server_identifier="server123", category="console_excerpt", now=NOW + timedelta(hours=1))
    assert not diagnostic_collection_allowed(approval, tenant_id=7, server_identifier="server123", category="console_excerpt", now=NOW, resource_pressure=True)
    assert not diagnostic_collection_allowed(None, tenant_id=7, server_identifier="server123", category="console_excerpt", now=NOW)


def test_recovery_requires_three_consecutive_healthy_checks():
    assert recovery_state(
        current_state=MonitoringState.INVESTIGATING,
        consecutive_healthy_checks=1,
        now=NOW,
    ) is MonitoringState.RECOVERY_CHECK
    assert recovery_state(
        current_state=MonitoringState.RECOVERY_CHECK,
        consecutive_healthy_checks=2,
        now=NOW,
    ) is MonitoringState.RECOVERY_CHECK
    assert recovery_state(
        current_state=MonitoringState.RECOVERY_CHECK,
        consecutive_healthy_checks=3,
        now=NOW,
    ) is MonitoringState.STABLE


def test_expired_approval_stops_investigation_even_if_fault_remains():
    approval = create_diagnostic_approval(
        tenant_id=7,
        server_identifier="server123",
        actor=ApprovalActor.OWNER,
        approver_id="discord:123456789",
        reason="Investigate",
        categories={"console_excerpt"},
        approved_at=NOW,
        duration=timedelta(days=7),
        approval_id="approval-expiry",
    )
    assert recovery_state(
        current_state=MonitoringState.INVESTIGATING,
        consecutive_healthy_checks=0,
        now=NOW + timedelta(days=7),
        approval=approval,
    ) is MonitoringState.EXPIRED


def test_invalid_timestamps_and_assessment_windows_are_rejected():
    with pytest.raises(ValueError):
        Observation("game_probe", False, datetime(2026, 12, 20, 12, 0))
    with pytest.raises(ValueError):
        assess_observations([], now=NOW, freshness=timedelta(0))
