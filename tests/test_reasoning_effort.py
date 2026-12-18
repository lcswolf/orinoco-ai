"""Tests for deterministic, resource-aware reasoning effort selection."""

import pytest

from orinoco.reasoning_effort import select_reasoning_effort


def test_short_request_uses_quick_effort_without_model_classification():
    decision = select_reasoning_effort("Can you help?")
    assert (decision.level, decision.reason, decision.downgraded) == (
        "quick", "short_request", False
    )


def test_routine_support_request_uses_standard_effort():
    decision = select_reasoning_effort(
        "My Minecraft server will not start. What should I check first?"
    )
    assert decision.level == "standard"
    assert decision.reason == "routine_support"


def test_logs_and_errors_receive_deep_effort():
    decision = select_reasoning_effort(
        "Please inspect these logs: Traceback (most recent call last):\n"
        "RuntimeError: connection refused"
    )
    assert decision.level == "deep"
    assert decision.reason == "diagnostic_or_long_input"


def test_complex_investigation_receives_expert_effort_when_allowed():
    decision = select_reasoning_effort(
        "Investigate the root cause and compare an end-to-end migration plan.",
        maximum_effort="expert",
    )
    assert decision.level == "expert"
    assert decision.reason == "complex_investigation"


def test_administrator_maximum_caps_selected_effort():
    decision = select_reasoning_effort(
        "Investigate the root cause and compare an end-to-end migration plan.",
        maximum_effort="standard",
    )
    assert decision.level == "standard"
    assert decision.downgraded is False


@pytest.mark.parametrize(
    ("signals", "expected"),
    [
        ({"cpu_pressure_percent": 82}, "deep"),
        ({"cpu_pressure_percent": 97}, "standard"),
        ({"queue_depth": 4}, "deep"),
        ({"queue_depth": 9}, "standard"),
        ({"recent_latency_seconds": 50}, "deep"),
        ({"recent_latency_seconds": 100}, "standard"),
    ],
)
def test_resource_pressure_reduces_expert_effort(signals, expected):
    decision = select_reasoning_effort(
        "Investigate the root cause and compare an end-to-end migration plan.",
        maximum_effort="expert",
        **signals,
    )
    assert decision.level == expected
    assert decision.reason == "resource_pressure"
    assert decision.downgraded is True


def test_pressure_never_reduces_below_quick():
    decision = select_reasoning_effort(
        "Short question?", cpu_pressure_percent=100, queue_depth=99
    )
    assert decision.level == "quick"


def test_invalid_effort_and_pressure_inputs_are_rejected():
    with pytest.raises(ValueError):
        select_reasoning_effort("hello", maximum_effort="unlimited")
    with pytest.raises(ValueError):
        select_reasoning_effort("hello", cpu_pressure_percent=101)
    with pytest.raises(ValueError):
        select_reasoning_effort("hello", queue_depth=-1)



def test_customer_deeper_answer_requests_deep_effort_within_admin_cap():
    decision = select_reasoning_effort(
        "Can you explain this?",
        maximum_effort="deep",
        requested_effort="deep",
    )
    assert decision.level == "deep"
    assert decision.reason == "customer_requested_deeper_answer"


def test_customer_deeper_answer_cannot_exceed_admin_maximum_or_pressure_limits():
    capped = select_reasoning_effort(
        "Can you explain this?",
        maximum_effort="standard",
        requested_effort="deep",
    )
    pressured = select_reasoning_effort(
        "Can you explain this?",
        maximum_effort="expert",
        requested_effort="deep",
        cpu_pressure_percent=97,
    )
    assert capped.level == "standard"
    assert pressured.level == "standard"
    assert pressured.downgraded is True
