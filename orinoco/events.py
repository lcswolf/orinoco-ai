"""Central catalogue and safe emitter for Orinoco operational events.

Event codes are stable identifiers used by logs, diagnostics and future alerts.
Only explicitly allowlisted, bounded metadata is attached to each record.
"""
from __future__ import annotations

import logging
import math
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

_INTEGER_FIELDS = {
    "cpu_count": (1, 256),
    "inference_threads": (1, 64),
    "http_status": (100, 599),
    "retry_attempt": (1, 2),
    "memory_limit_bytes": (0, 9_223_372_036_854_775_807),
    "settings_count": (0, 10_000),
    "identity_version": (0, 2_147_483_647),
}
_FLOAT_FIELDS = {
    "cpu_percent": (0.0, 100.0),
    "latency_ms": (0.0, 3_600_000.0),
}
_STRING_FIELDS = {
    "app_version": r"[A-Za-z0-9][A-Za-z0-9.+_-]{0,63}",
    "build_id": r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}",
    "error_code": r"[a-z0-9_.-]{1,64}",
    "failure_stage": r"[a-z0-9_.-]{1,64}",
    "response_shape": r"[a-z0-9_.-]{1,64}",
    "model": r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,99}",
}
_ALLOWED_DRAFT_SIGNALS = {
    "reasoning_tag",
    "analysis_prefix",
    "instruction_narration",
    "planning_language",
    "draft_heading",
    "repetitive_output",
}


def _safe_metadata(metadata: dict[str, Any]) -> dict[str, Any]:
    """Return only known, type-checked, bounded operational metadata."""
    safe: dict[str, Any] = {}
    for key, value in metadata.items():
        if key in _INTEGER_FIELDS:
            bounds = _INTEGER_FIELDS[key]
            if isinstance(value, int) and not isinstance(value, bool) and bounds[0] <= value <= bounds[1]:
                safe[key] = value
        elif key in _FLOAT_FIELDS:
            bounds = _FLOAT_FIELDS[key]
            if (
                isinstance(value, (int, float))
                and not isinstance(value, bool)
                and bounds[0] <= value <= bounds[1]
                and math.isfinite(value)
            ):
                safe[key] = float(value)
        elif key in _STRING_FIELDS:
            if isinstance(value, str) and re.fullmatch(_STRING_FIELDS[key], value):
                safe[key] = value
        elif key == "draft_signals" and isinstance(value, (list, tuple, set)):
            signals = sorted(
                item for item in value
                if isinstance(item, str) and item in _ALLOWED_DRAFT_SIGNALS
            )
            if signals:
                safe[key] = signals
    return safe


def emit_event(logger: logging.Logger, event_code: str, **metadata: Any) -> None:
    """Emit a catalogued event with fixed severity/message and safe metadata.

    Unknown codes fail loudly so new operational events must be deliberately
    added to the catalogue instead of silently creating unclassified records.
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
    logger.log(definition.level, message, extra={"event_code": event_code, **safe})
