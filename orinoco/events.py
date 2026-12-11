"""Central catalogue and safe emitter for Orinoco operational events.

Event codes are stable identifiers used by logs, diagnostics and (later) alerts.
Only explicitly allowlisted, bounded metadata is attached to a record.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Any

@dataclass(frozen=True)
class EventDefinition:
    level: int
    message: str

EVENTS: dict[str, EventDefinition] = {
    "app.startup": EventDefinition(logging.INFO, "Orinoco application starting."),
    "resources.detected": EventDefinition(logging.INFO, "Container resources detected."),
    "settings.loaded": EventDefinition(logging.INFO, "Administrator application settings loaded."),
    "settings.load_failed": EventDefinition(logging.ERROR, "Application settings could not be loaded safely."),
    "identity.loaded": EventDefinition(logging.INFO, "Assistant identity loaded."),
    "identity.activation_failed": EventDefinition(logging.WARNING, "Assistant identity activation failed."),
    "http.unhandled_exception": EventDefinition(logging.ERROR, "Unhandled HTTP request exception."),
    "llm.request_failed": EventDefinition(logging.ERROR, "Local model request failed."),
    "llm.response_retry": EventDefinition(logging.WARNING, "Local model response validation retry started."),
    "llm.response_retry_failed": EventDefinition(logging.ERROR, "Local model response retry failed."),
    "performance.high_cpu": EventDefinition(logging.WARNING, "Sustained high CPU pressure detected during local inference."),
    "discord.panel_link.operator_configuration_failed": EventDefinition(logging.ERROR, "Discord Panel linking blocked by operator configuration."),
    "discord.panel_link.panel_request_failed": EventDefinition(logging.WARNING, "Discord Panel link verification failed at the provider."),
}

_FIELD_RULES: dict[str, tuple[type, float, float, str | None]] = {
    "cpu_percent": (float, 0, 100, None),
    "cpu_count": (int, 1, 256, None),
    "inference_threads": (int, 1, 64, None),
    "http_status": (int, 100, 599, None),
    "latency_ms": (float, 0, 3_600_000, None),
    "retry_attempt": (int, 1, 2, None),
    "error_code": (str, 0, 0, r"[a-z0-9_.-]{1,64}"),
    "failure_stage": (str, 0, 0, r"[a-z0-9_.-]{1,64}"),
    "response_shape": (str, 0, 0, r"[a-z0-9_.-]{1,64}"),
    "model": (str, 0, 0, r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,99}"),
    "draft_signals": (list, 0, 0, None),
}
_ALLOWED_DRAFT_SIGNALS = {
    "reasoning_tag", "analysis_prefix", "instruction_narration",
    "planning_language", "draft_heading", "repetitive_output",
}

def _safe_metadata(metadata: dict[str, Any]) -> dict[str, Any]:
    safe: dict[str, Any] = {}
    for key, value in metadata.items():
        rule = _FIELD_RULES.get(key)
        if rule is None:
            continue
        expected, minimum, maximum, pattern = rule
        if expected is int:
            if isinstance(value, int) and not isinstance(value, bool) and minimum <= value <= maximum:
                safe[key] = value
        elif expected is float:
            if isinstance(value, (int, float)) and not isinstance(value, bool) and minimum <= value <= maximum:
                safe[key] = value
        elif expected is str:
            if isinstance(value, str) and re.fullmatch(pattern or r"(?!)", value):
                safe[key] = value
        elif expected is list and isinstance(value, (list, tuple, set)):
            signals = sorted(item for item in value if isinstance(item, str) and item in _ALLOWED_DRAFT_SIGNALS)
            if signals:
                safe[key] = signals
    return safe

def emit_event(logger: logging.Logger, event_code: str, **metadata: Any) -> None:
    """Emit one catalogued event with fixed severity/message and safe metadata.

    Unknown event codes fail loudly during development rather than silently
    creating unclassifiable operational events.
    """
    definition = EVENTS.get(event_code)
    if definition is None:
        raise ValueError(f"Unknown Orinoco event code: {event_code}")
    safe = _safe_metadata(metadata)
    suffix = " ".join(
        f"{key}={','.join(value) if isinstance(value, list) else value}"
        for key, value in sorted(safe.items())
    )
    message = f"{definition.message} ({suffix})" if suffix else definition.message
    logger.log(definition.level, message, extra={
        "event_code": event_code,
        **safe,
    })
