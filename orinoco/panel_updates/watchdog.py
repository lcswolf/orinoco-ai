"""Alert-only Wings health watchdog policy.

This module evaluates bounded observations and opens an incident circuit after
repeated failures. It never recommends or executes a service restart, invokes
systemctl, or contacts infrastructure hosts.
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
    CIRCUIT_OPEN = "circuit_open"


@dataclass(frozen=True, slots=True)
class WatchdogPolicy:
    failure_threshold: int = 3
    recovery_observations: int = 2

    def __post_init__(self) -> None:
        if not 1 <= self.failure_threshold <= 10:
            raise ValueError("failure_threshold must be between 1 and 10")
        if not 1 <= self.recovery_observations <= 10:
            raise ValueError("recovery_observations must be between 1 and 10")


@dataclass(frozen=True, slots=True)
class WatchdogState:
    consecutive_failures: int = 0
    consecutive_successes: int = 0
    circuit_open: bool = False


@dataclass(frozen=True, slots=True)
class WatchdogDecision:
    state: WatchdogState
    action: RecoveryAction
    reason: str


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Watchdog timestamps must be timezone-aware")
    return value.astimezone(timezone.utc)


def observe(
    state: WatchdogState,
    health: HealthState,
    *,
    now: datetime,
    policy: WatchdogPolicy = WatchdogPolicy(),
) -> WatchdogDecision:
    """Record one observation and return an alert-only incident decision.

    UNKNOWN never counts as a failure. Repeated unhealthy observations open a
    circuit and alert an administrator; service recovery is deliberately not
    available in this protocol increment. A circuit closes only after stable
    healthy observations.
    """
    _utc(now)
    if state.circuit_open:
        if health is HealthState.HEALTHY:
            successes = state.consecutive_successes + 1
            if successes >= policy.recovery_observations:
                return WatchdogDecision(
                    WatchdogState(0, 0, False),
                    RecoveryAction.NONE,
                    "Node recovered; alert circuit reset after stable observations.",
                )
            return WatchdogDecision(
                WatchdogState(state.consecutive_failures, successes, True),
                RecoveryAction.ALERT,
                "Node is responding; awaiting stable recovery observations.",
            )
        return WatchdogDecision(
            WatchdogState(state.consecutive_failures, 0, True),
            RecoveryAction.CIRCUIT_OPEN,
            "Incident circuit remains open; administrator investigation is required.",
        )

    if health is HealthState.UNKNOWN:
        return WatchdogDecision(
            WatchdogState(state.consecutive_failures, 0, False),
            RecoveryAction.ALERT,
            "Health is unknown; do not infer failure or take service action.",
        )

    if health is HealthState.HEALTHY:
        return WatchdogDecision(
            WatchdogState(0, state.consecutive_successes + 1, False),
            RecoveryAction.NONE,
            "Wings health check succeeded.",
        )

    failures = state.consecutive_failures + 1
    if failures < policy.failure_threshold:
        return WatchdogDecision(
            WatchdogState(failures, 0, False),
            RecoveryAction.ALERT,
            "Wings health check failed; waiting for confirmation.",
        )

    return WatchdogDecision(
        WatchdogState(failures, 0, True),
        RecoveryAction.CIRCUIT_OPEN,
        "Repeated Wings health failures confirmed; administrator investigation is required. No automatic restart is available.",
    )
