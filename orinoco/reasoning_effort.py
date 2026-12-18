"""Deterministic request-effort selection for bounded local inference.

This module never calls a model and deliberately does not inspect or retain
conversation history. It uses the current request plus operational pressure
signals supplied by the caller.
"""
from __future__ import annotations

from dataclasses import dataclass


EFFORT_LEVELS = ("quick", "standard", "deep", "expert")
_DEFAULT_MAX_EFFORT = "deep"

_DIAGNOSTIC_MARKERS = (
    "traceback", "stack trace", "exception", "error:", "fatal", "crash",
    "failed", "failure", "log:", "logs:", "stderr", "stdout",
    "connection refused", "timeout", "timed out", "out of memory",
    "oom", "segmentation fault",
)
_EXPERT_MARKERS = (
    "architecture", "architectural", "design a", "design an", "trade-off",
    "tradeoff", "compare", "migration plan", "rollout plan", "root cause",
    "investigate", "multi-step", "step by step", "end-to-end",
)


@dataclass(frozen=True)
class EffortDecision:
    """Safe, privacy-preserving metadata for one inference request."""

    level: str
    reason: str
    downgraded: bool = False


def _normalise_level(value: str, *, field: str) -> int:
    if not isinstance(value, str) or value not in EFFORT_LEVELS:
        raise ValueError(f"{field} must be one of: {', '.join(EFFORT_LEVELS)}.")
    return EFFORT_LEVELS.index(value)


def _base_effort(message: str) -> tuple[int, str]:
    text = message.casefold()
    if any(marker in text for marker in _EXPERT_MARKERS):
        return 3, "complex_investigation"
    if (
        any(marker in text for marker in _DIAGNOSTIC_MARKERS)
        or "\x60\x60\x60" in text
        or text.count("\n") >= 3
        or len(message) >= 2400
    ):
        return 2, "diagnostic_or_long_input"
    support_markers = ("server", "minecraft", "rust", "plugin", "mod", "install", "configure", "troubleshoot", "not working", "wont start", "cannot start", "crash", "error", "failed")
    if len(message.strip()) <= 40 and not any(marker in text for marker in support_markers):
        return 0, "short_request"
    return 1, "routine_support"


def select_reasoning_effort(
    message: str,
    *,
    maximum_effort: str = _DEFAULT_MAX_EFFORT,
    cpu_pressure_percent: float | None = None,
    queue_depth: int = 0,
    recent_latency_seconds: float | None = None,
    requested_effort: str | None = None,
) -> EffortDecision:
    """Select a bounded effort level without an additional model/classifier call.

    Pressure can only reduce effort. A caller remains responsible for enforcing
    model-specific token/time budgets and any administrator policy.
    """
    if not isinstance(message, str):
        raise TypeError("message must be text")
    if not isinstance(queue_depth, int) or isinstance(queue_depth, bool) or queue_depth < 0:
        raise ValueError("queue_depth must be a non-negative integer")
    maximum_index = _normalise_level(maximum_effort, field="maximum_effort")
    selected, reason = _base_effort(message)
    if requested_effort is not None:
        requested_index = _normalise_level(requested_effort, field="requested_effort")
        selected = max(selected, requested_index)
        reason = "customer_requested_deeper_answer" if requested_index > 0 else reason
    selected = min(selected, maximum_index)

    downgrades = 0
    if cpu_pressure_percent is not None:
        if cpu_pressure_percent < 0 or cpu_pressure_percent > 100:
            raise ValueError("cpu_pressure_percent must be between 0 and 100")
        if cpu_pressure_percent >= 95:
            downgrades = max(downgrades, 2)
        elif cpu_pressure_percent >= 80:
            downgrades = max(downgrades, 1)
    if queue_depth >= 8:
        downgrades = max(downgrades, 2)
    elif queue_depth >= 4:
        downgrades = max(downgrades, 1)
    if recent_latency_seconds is not None:
        if recent_latency_seconds < 0:
            raise ValueError("recent_latency_seconds must be non-negative")
        if recent_latency_seconds >= 90:
            downgrades = max(downgrades, 2)
        elif recent_latency_seconds >= 45:
            downgrades = max(downgrades, 1)

    final_index = max(0, selected - downgrades)
    was_downgraded = final_index < selected
    if was_downgraded:
        reason = "resource_pressure"
    return EffortDecision(
        level=EFFORT_LEVELS[final_index],
        reason=reason,
        downgraded=was_downgraded,
    )
