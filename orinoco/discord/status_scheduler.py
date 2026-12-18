"""Adaptive cadence policy for non-essential Discord server status refreshes.

The policy is deliberately pure: the shared scheduler supplies current resource,
queue and provider measurements, then persists the returned due time. It does
not create per-guild timers or perform network I/O.
"""

from __future__ import annotations

from dataclasses import dataclass


BASE_INTERVAL_SECONDS = 300
MODERATE_INTERVAL_SECONDS = 480
HIGH_INTERVAL_SECONDS = 600
PRESSURE_INTERVAL_SECONDS = 900
MAX_RETRY_INTERVAL_SECONDS = 3600


@dataclass(frozen=True)
class StatusPollDecision:
    """Next status-refresh cadence and a safe, low-cardinality explanation."""

    interval_seconds: int
    reason: str


def compute_status_poll_decision(
    *,
    current_interval_seconds: int | None = None,
    cpu_pressure_ratio: float = 0.0,
    memory_pressure_ratio: float = 0.0,
    support_queue_depth: int = 0,
    support_queue_oldest_seconds: int = 0,
    support_processing_seconds: int = 0,
    discord_retry_after_seconds: int = 0,
    provider_retry_after_seconds: int = 0,
    provider_latency_ms: int = 0,
    provider_consecutive_failures: int = 0,
    stable_successes: int = 0,
) -> StatusPollDecision:
    """Choose a five-minute target and back off when Orinoco or providers are busy.

    Provider and Discord Retry-After values are tracked independently, both
    bounded to one hour. Recovery is hysteretic: a slower interval is retained
    until three consecutive healthy observations have been recorded.
    """
    if current_interval_seconds is not None and (
        isinstance(current_interval_seconds, bool)
        or not isinstance(current_interval_seconds, int)
        or not BASE_INTERVAL_SECONDS <= current_interval_seconds <= MAX_RETRY_INTERVAL_SECONDS
    ):
        raise ValueError("Current status interval is outside the supported range.")

    for value in (cpu_pressure_ratio, memory_pressure_ratio):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0.0 <= value <= 1.0:
            raise ValueError("Resource pressure ratios must be between zero and one.")

    counters = (
        support_queue_depth,
        support_queue_oldest_seconds,
        support_processing_seconds,
        discord_retry_after_seconds,
        provider_retry_after_seconds,
        provider_latency_ms,
        provider_consecutive_failures,
        stable_successes,
    )
    if any(isinstance(value, bool) or not isinstance(value, int) or value < 0 for value in counters):
        raise ValueError("Scheduler counters and durations must be non-negative integers.")

    current = current_interval_seconds or BASE_INTERVAL_SECONDS

    if provider_retry_after_seconds:
        target = min(MAX_RETRY_INTERVAL_SECONDS, max(BASE_INTERVAL_SECONDS, provider_retry_after_seconds))
        return StatusPollDecision(max(current, target), "provider_rate_limit")

    if discord_retry_after_seconds:
        target = min(MAX_RETRY_INTERVAL_SECONDS, max(BASE_INTERVAL_SECONDS, discord_retry_after_seconds))
        return StatusPollDecision(max(current, target), "discord_rate_limit")

    if (
        cpu_pressure_ratio >= 0.95
        or memory_pressure_ratio >= 0.95
        or support_queue_oldest_seconds >= 1200
    ):
        return StatusPollDecision(max(current, PRESSURE_INTERVAL_SECONDS), "critical_pressure")

    if provider_consecutive_failures >= 3:
        return StatusPollDecision(max(current, PRESSURE_INTERVAL_SECONDS), "provider_backoff")

    if (
        cpu_pressure_ratio >= 0.85
        or memory_pressure_ratio >= 0.85
        or support_queue_depth >= 8
        or support_queue_oldest_seconds >= 300
        or provider_consecutive_failures >= 1
        or provider_latency_ms >= 5000
        or support_processing_seconds >= 300
    ):
        return StatusPollDecision(max(current, HIGH_INTERVAL_SECONDS), "high_load")

    if (
        cpu_pressure_ratio >= 0.70
        or memory_pressure_ratio >= 0.75
        or support_queue_depth >= 3
        or support_queue_oldest_seconds >= 60
        or provider_latency_ms >= 2000
        or support_processing_seconds >= 120
    ):
        return StatusPollDecision(max(current, MODERATE_INTERVAL_SECONDS), "moderate_load")

    if current > BASE_INTERVAL_SECONDS and stable_successes < 3:
        return StatusPollDecision(current, "recovering")

    return StatusPollDecision(BASE_INTERVAL_SECONDS, "normal")
