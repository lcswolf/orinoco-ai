"""Tests for bounded automatic Wings recovery policy."""
from datetime import datetime, timedelta, timezone

import pytest

from orinoco.panel_updates.watchdog import (
    HealthState, RecoveryAction, WatchdogPolicy, WatchdogState,
    observe, record_restart,
)

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)


def fail_three(state=None, policy=WatchdogPolicy()):
    state = state or WatchdogState()
    for offset in range(3):
        decision = observe(state, HealthState.UNHEALTHY,
                           now=NOW + timedelta(seconds=offset * 30), policy=policy)
        state = decision.state
    return decision


def test_restart_only_after_three_consecutive_failures():
    state = WatchdogState()
    first = observe(state, HealthState.UNHEALTHY, now=NOW)
    second = observe(first.state, HealthState.UNHEALTHY, now=NOW + timedelta(seconds=30))
    third = observe(second.state, HealthState.UNHEALTHY, now=NOW + timedelta(seconds=60))
    assert first.action is RecoveryAction.ALERT
    assert second.action is RecoveryAction.ALERT
    assert third.action is RecoveryAction.RESTART_WINGS


def test_unknown_health_never_triggers_restart():
    decision = observe(WatchdogState(2), HealthState.UNKNOWN, now=NOW)
    assert decision.action is RecoveryAction.ALERT
    assert decision.state.consecutive_failures == 2


def test_success_resets_failure_streak():
    decision = observe(WatchdogState(2), HealthState.HEALTHY, now=NOW)
    assert decision.action is RecoveryAction.NONE
    assert decision.state.consecutive_failures == 0


def test_restart_cooldown_prevents_restart_loop():
    policy = WatchdogPolicy(restart_cooldown_seconds=900)
    state = record_restart(WatchdogState(), now=NOW - timedelta(minutes=2))
    decision = fail_three(state, policy)
    assert decision.action is RecoveryAction.ALERT
    assert "cooldown" in decision.reason


def test_hourly_restart_budget_opens_circuit():
    policy = WatchdogPolicy(max_restarts_per_hour=2)
    state = record_restart(WatchdogState(), now=NOW - timedelta(minutes=20))
    state = record_restart(state, now=NOW - timedelta(minutes=10))
    decision = fail_three(state, policy)
    assert decision.action is RecoveryAction.CIRCUIT_OPEN
    assert decision.state.circuit_open is True


def test_open_circuit_requires_stable_recovery_observations():
    policy = WatchdogPolicy(recovery_observations=2)
    state = WatchdogState(consecutive_failures=5, circuit_open=True)
    first = observe(state, HealthState.HEALTHY, now=NOW, policy=policy)
    second = observe(first.state, HealthState.HEALTHY,
                     now=NOW + timedelta(seconds=30), policy=policy)
    assert first.state.circuit_open is True
    assert second.state.circuit_open is False
    assert second.action is RecoveryAction.NONE


def test_restart_record_prunes_old_events():
    old = NOW - timedelta(hours=2)
    state = record_restart(WatchdogState(restart_timestamps=(old,)), now=NOW)
    assert state.restart_timestamps == (NOW,)


@pytest.mark.parametrize("field,value", [
    ("failure_threshold", 0), ("failure_threshold", 11),
    ("restart_cooldown_seconds", 1), ("max_restarts_per_hour", 6),
])
def test_policy_rejects_unsafe_limits(field, value):
    with pytest.raises(ValueError):
        WatchdogPolicy(**{field: value})


def test_naive_timestamps_are_rejected():
    with pytest.raises(ValueError, match="timezone-aware"):
        observe(WatchdogState(), HealthState.HEALTHY, now=datetime(2026, 12, 20))
