"""Conservative Wings health watchdog policy.

This module decides whether a node needs a controlled restart. It never
executes systemctl or contacts infrastructure hosts; a registered maintenance
agent must perform the separately authenticated, allowlisted action.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import StrEnum


class HealthState(StrEnum):
    HEALTHY = "healthy"
    UNHEALTHY = "unhealthy"
    UNKNOWN = "unknown"


class RecoveryAction(StrEnum):
    NONE = "none"
    ALERT = "alert"
    RESTART_WINGS = "restart_wings"
    CIRCUIT_OPEN = "circuit_open"


@dataclass(frozen=True, slots=True)
class WatchdogPolicy:
    failure_threshold: int = 3
    restart_cooldown_seconds: int = 900
    max_restarts_per_hour: int = 2
    recovery_observations: int = 2

    def __post_init__(self) -> None:
        if not 1 <= self.failure_threshold <= 10:
            raise ValueError("failure_threshold must be between 1 and 10")
        if not 60 <= self.restart_cooldown_seconds <= 86400:
            raise ValueError("restart cooldown must be between 60 seconds and 24 hours")
        if not 1 <= self.max_restarts_per_hour <= 5:
            raise ValueError("max_restarts_per_hour must be between 1 and 5")
        if not 1 <= self.recovery_observations <= 10:
            raise ValueError("recovery_observations must be between 1 and 10")


@dataclass(frozen=True, slots=True)
class WatchdogState:
    consecutive_failures: int = 0
    consecutive_successes: int = 0
    restart_timestamps: tuple[datetime, ...] = ()
    last_restart_at: datetime | None = None
    circuit_open: bool = False


@dataclass(frozen=True, slots=True)
class WatchdogDecision:
    state: WatchdogState
    action: RecoveryAction
    reason: str


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        raise ValueError("Watchdog timestamps must be timezone-aware")
    return value.astimezone(timezone.utc)


def observe(
    state: WatchdogState,
    health: HealthState,
    *,
    now: datetime,
    policy: WatchdogPolicy = WatchdogPolicy(),
) -> WatchdogDecision:
    """Record one observation and return a bounded recovery recommendation.

    UNKNOWN never counts as a failure. Restart is recommended only after
    repeated unhealthy observations, cooldown and hourly budget checks.
    """
    current = _utc(now)
    recent = tuple(
        _utc(stamp) for stamp in state.restart_timestamps
        if current - _utc(stamp) < timedelta(hours=1)
    )
    last_restart = _utc(state.last_restart_at) if state.last_restart_at else None

    if state.circuit_open:
        if health is HealthState.HEALTHY:
            successes = state.consecutive_successes + 1
            if successes >= policy.recovery_observations:
                new_state = WatchdogState(0, 0, recent, last_restart, False)
                return WatchdogDecision(new_state, RecoveryAction.NONE,
                                         "Node recovered; restart circuit reset.")
            return WatchdogDecision(
                WatchdogState(state.consecutive_failures, successes, recent, last_restart, True),
                RecoveryAction.ALERT, "Node is responding; awaiting stable recovery observations.",
            )
        return WatchdogDecision(
            WatchdogState(state.consecutive_failures, 0, recent, last_restart, True),
            RecoveryAction.CIRCUIT_OPEN,
            "Automatic restarts are paused; administrator investigation is required.",
        )

    if health is HealthState.UNKNOWN:
        return WatchdogDecision(
            WatchdogState(state.consecutive_failures, 0, recent, last_restart, False),
            RecoveryAction.ALERT, "Health is unknown; do not restart on an inconclusive check.",
        )

    if health is HealthState.HEALTHY:
        return WatchdogDecision(
            WatchdogState(0, state.consecutive_successes + 1, recent, last_restart, False),
            RecoveryAction.NONE, "Wings health check succeeded.",
        )

    failures = state.consecutive_failures + 1
    next_state = WatchdogState(failures, 0, recent, last_restart, False)
    if failures < policy.failure_threshold:
        return WatchdogDecision(next_state, RecoveryAction.ALERT,
                                "Wings health check failed; waiting for confirmation.")

    if len(recent) >= policy.max_restarts_per_hour:
        locked = WatchdogState(failures, 0, recent, last_restart, True)
        return WatchdogDecision(locked, RecoveryAction.CIRCUIT_OPEN,
                                "Hourly restart limit reached; automatic recovery paused.")

    if last_restart and current - last_restart < timedelta(seconds=policy.restart_cooldown_seconds):
        return WatchdogDecision(next_state, RecoveryAction.ALERT,
                                "Restart cooldown is active; administrator notified.")

    return WatchdogDecision(next_state, RecoveryAction.RESTART_WINGS,
                            "Repeated health failures confirmed; request one controlled Wings restart.")


def record_restart(
    state: WatchdogState, *, now: datetime
) -> WatchdogState:
    """Record a restart only after the maintenance agent confirms it was attempted."""
    current = _utc(now)
    recent = tuple(
        _utc(stamp) for stamp in state.restart_timestamps
        if current - _utc(stamp) < timedelta(hours=1)
    )
    return WatchdogState(
        state.consecutive_failures, 0, (*recent, current), current, state.circuit_open
    )
