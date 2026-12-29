"""Tests for the alert-only Wings health watchdog policy."""
from datetime import datetime, timezone

import pytest

from orinoco.panel_updates.watchdog import (
    HealthState, RecoveryAction, WatchdogPolicy, WatchdogState, observe,
)

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)


def fail_three(state=None, policy=WatchdogPolicy()):
    state = state or WatchdogState()
    for _ in range(3):
        decision = observe(state, HealthState.UNHEALTHY, now=NOW, policy=policy)
        state = decision.state
    return decision


def test_three_consecutive_failures_open_alert_circuit_without_restart():
    state = WatchdogState()
    first = observe(state, HealthState.UNHEALTHY, now=NOW)
    second = observe(first.state, HealthState.UNHEALTHY, now=NOW)
    third = observe(second.state, HealthState.UNHEALTHY, now=NOW)
    assert first.action is RecoveryAction.ALERT
    assert second.action is RecoveryAction.ALERT
    assert third.action is RecoveryAction.CIRCUIT_OPEN
    assert third.state.circuit_open is True
    assert "No automatic restart is available" in third.reason
    assert not hasattr(RecoveryAction, "RESTART_WINGS")


def test_unknown_health_never_counts_as_failure_or_triggers_service_action():
    decision = observe(WatchdogState(2), HealthState.UNKNOWN, now=NOW)
    assert decision.action is RecoveryAction.ALERT
    assert decision.state.consecutive_failures == 2
    assert decision.state.circuit_open is False


def test_success_resets_failure_streak():
    decision = observe(WatchdogState(2), HealthState.HEALTHY, now=NOW)
    assert decision.action is RecoveryAction.NONE
    assert decision.state.consecutive_failures == 0


def test_open_circuit_requires_stable_recovery_observations():
    policy = WatchdogPolicy(recovery_observations=2)
    state = WatchdogState(consecutive_failures=3, circuit_open=True)
    first = observe(state, HealthState.HEALTHY, now=NOW, policy=policy)
    second = observe(first.state, HealthState.HEALTHY, now=NOW, policy=policy)
    assert first.state.circuit_open is True
    assert first.action is RecoveryAction.ALERT
    assert second.state.circuit_open is False
    assert second.action is RecoveryAction.NONE


@pytest.mark.parametrize("field,value", [
    ("failure_threshold", 0), ("failure_threshold", 11),
    ("recovery_observations", 0), ("recovery_observations", 11),
])
def test_policy_rejects_unsafe_limits(field, value):
    with pytest.raises(ValueError):
        WatchdogPolicy(**{field: value})


def test_naive_timestamps_are_rejected():
    with pytest.raises(ValueError, match="timezone-aware"):
        observe(WatchdogState(), HealthState.HEALTHY, now=datetime(2026, 12, 20))
