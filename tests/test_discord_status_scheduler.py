"""Tests for the adaptive Discord status polling policy."""

import pytest

from orinoco.discord.status_scheduler import (
    BASE_INTERVAL_SECONDS,
    HIGH_INTERVAL_SECONDS,
    MODERATE_INTERVAL_SECONDS,
    PRESSURE_INTERVAL_SECONDS,
    compute_status_poll_decision,
)


def test_normal_status_refresh_target_is_five_minutes():
    decision = compute_status_poll_decision()
    assert decision.interval_seconds == 300
    assert decision.reason == "normal"


def test_moderate_pressure_delays_nonessential_refresh():
    decision = compute_status_poll_decision(cpu_pressure_ratio=0.72)
    assert decision.interval_seconds == MODERATE_INTERVAL_SECONDS
    assert decision.reason == "moderate_load"


def test_high_support_queue_pressure_delays_status_refresh():
    decision = compute_status_poll_decision(
        support_queue_depth=10,
        support_queue_oldest_seconds=90,
    )
    assert decision.interval_seconds == HIGH_INTERVAL_SECONDS
    assert decision.reason == "high_load"


def test_critical_resource_pressure_slows_status_refresh():
    decision = compute_status_poll_decision(memory_pressure_ratio=0.97)
    assert decision.interval_seconds == PRESSURE_INTERVAL_SECONDS
    assert decision.reason == "critical_pressure"


def test_provider_failures_back_off_more_aggressively():
    decision = compute_status_poll_decision(provider_consecutive_failures=4)
    assert decision.interval_seconds == PRESSURE_INTERVAL_SECONDS
    assert decision.reason == "provider_backoff"


def test_discord_retry_after_is_honoured_and_bounded():
    decision = compute_status_poll_decision(
        current_interval_seconds=600,
        discord_retry_after_seconds=120,
    )
    assert decision.interval_seconds == 600
    assert decision.reason == "discord_rate_limit"

    capped = compute_status_poll_decision(discord_retry_after_seconds=9000)
    assert capped.interval_seconds == 3600


def test_recovery_keeps_slower_cadence_until_three_stable_successes():
    assert compute_status_poll_decision(
        current_interval_seconds=900,
        stable_successes=2,
    ).interval_seconds == 900
    assert compute_status_poll_decision(
        current_interval_seconds=900,
        stable_successes=3,
    ).interval_seconds == BASE_INTERVAL_SECONDS


def test_invalid_resource_pressure_is_rejected():
    with pytest.raises(ValueError):
        compute_status_poll_decision(cpu_pressure_ratio=1.5)


def test_invalid_scheduler_counters_are_rejected():
    with pytest.raises(ValueError):
        compute_status_poll_decision(support_queue_depth=-1)


def test_boolean_is_not_accepted_as_interval():
    with pytest.raises(ValueError):
        compute_status_poll_decision(current_interval_seconds=True)


def test_fractional_interval_is_rejected():
    with pytest.raises(ValueError):
        compute_status_poll_decision(current_interval_seconds=300.5)



def test_slow_provider_latency_delays_status_refresh():
    moderate = compute_status_poll_decision(provider_latency_ms=2500)
    assert moderate.interval_seconds == MODERATE_INTERVAL_SECONDS
    assert moderate.reason == "moderate_load"

    high = compute_status_poll_decision(provider_latency_ms=5500)
    assert high.interval_seconds == HIGH_INTERVAL_SECONDS
    assert high.reason == "high_load"


def test_invalid_provider_latency_is_rejected():
    with pytest.raises(ValueError):
        compute_status_poll_decision(provider_latency_ms=-1)
    with pytest.raises(ValueError):
        compute_status_poll_decision(provider_latency_ms=True)



def test_provider_retry_after_is_honoured_and_bounded_separately_from_discord():
    provider = compute_status_poll_decision(provider_retry_after_seconds=720)
    assert provider.interval_seconds == 720
    assert provider.reason == "provider_rate_limit"

    discord = compute_status_poll_decision(discord_retry_after_seconds=180)
    assert discord.interval_seconds == 300
    assert discord.reason == "discord_rate_limit"

    capped = compute_status_poll_decision(provider_retry_after_seconds=9000)
    assert capped.interval_seconds == 3600
    assert capped.reason == "provider_rate_limit"



def test_long_running_support_work_slows_nonessential_status_polling():
    decision = compute_status_poll_decision(support_processing_seconds=300)
    assert decision.interval_seconds == HIGH_INTERVAL_SECONDS
    assert decision.reason == "high_load"



def test_prolonged_support_processing_delays_status_refresh():
    moderate = compute_status_poll_decision(support_processing_seconds=120)
    assert moderate.interval_seconds == MODERATE_INTERVAL_SECONDS
    assert moderate.reason == "moderate_load"

    high = compute_status_poll_decision(support_processing_seconds=300)
    assert high.interval_seconds == HIGH_INTERVAL_SECONDS
    assert high.reason == "high_load"
