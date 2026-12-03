"""Typed, non-secret application settings and environment migration defaults."""

from __future__ import annotations

import os
from typing import Any

from orinoco.db import get_application_settings, get_database_path

SETTING_DEFINITIONS: dict[str, dict[str, Any]] = {
    "ai.context": {
        "label": "Model context length",
        "description": "Maximum context window for each local inference request.",
        "environment": "MODEL_CONTEXT",
        "default": 2048,
        "kind": "integer",
        "minimum": 1024,
        "maximum": 32768,
        "step": 256,
    },
    "ai.threads": {
        "label": "Inference threads",
        "description": "0 lets Orinoco choose automatically; positive values request a bounded thread count.",
        "environment": "AI_THREADS",
        "default": 0,
        "kind": "integer",
        "minimum": 0,
        "maximum": 64,
        "step": 1,
    },
    "ai.cpu_mode": {
        "label": "CPU mode",
        "description": "Automatic balancing, conservative background headroom, or maximum initial inference threads.",
        "environment": "ORINOCO_CPU_MODE",
        "default": "auto",
        "kind": "choice",
        "choices": ["auto", "conservative", "performance"],
    },
}


def _environment_value(key: str) -> object:
    definition = SETTING_DEFINITIONS[key]
    raw = os.environ.get(str(definition["environment"]))
    if raw is None or not raw.strip():
        return definition["default"]
    if definition["kind"] == "integer":
        try:
            value = int(raw)
        except ValueError:
            return definition["default"]
        if int(definition["minimum"]) <= value <= int(definition["maximum"]):
            return value
        return definition["default"]
    value = raw.strip().lower()
    return value if value in definition.get("choices", []) else definition["default"]


def get_application_setting(key: str) -> object:
    """Resolve one typed setting, preferring the administrator database over env defaults."""
    if key not in SETTING_DEFINITIONS:
        raise KeyError(key)
    stored = get_application_settings(database_path=get_database_path())
    if key not in stored:
        return _environment_value(key)
    value = stored[key]
    definition = SETTING_DEFINITIONS[key]
    if definition["kind"] == "integer":
        if isinstance(value, bool) or not isinstance(value, int):
            return _environment_value(key)
        if not int(definition["minimum"]) <= value <= int(definition["maximum"]):
            return _environment_value(key)
        return value
    if not isinstance(value, str) or value not in definition.get("choices", []):
        return _environment_value(key)
    return value


def validate_application_settings(values: dict[str, object]) -> dict[str, object]:
    """Validate a non-empty update batch against the public typed setting schema."""
    if not isinstance(values, dict) or not values:
        raise ValueError("Choose at least one setting to save.")
    validated: dict[str, object] = {}
    for key, value in values.items():
        definition = SETTING_DEFINITIONS.get(key)
        if definition is None:
            raise ValueError(f"Setting '{key}' is not editable here.")
        if definition["kind"] == "integer":
            if isinstance(value, bool) or not isinstance(value, int):
                raise ValueError(f"{definition['label']} must be a whole number.")
            if not int(definition["minimum"]) <= value <= int(definition["maximum"]):
                raise ValueError(
                    f"{definition['label']} must be between "
                    f"{definition['minimum']} and {definition['maximum']}."
                )
            if (value - int(definition["minimum"])) % int(definition["step"]) != 0:
                raise ValueError(f"{definition['label']} must use steps of {definition['step']}.")
        elif definition["kind"] == "choice":
            if not isinstance(value, str) or value not in definition["choices"]:
                raise ValueError(f"Choose a valid {definition['label'].lower()}.")
        validated[key] = value
    return validated


def describe_application_settings() -> list[dict[str, object]]:
    """Return editable setting metadata and resolved values, never environment secrets."""
    return [
        {
            "key": key,
            "label": definition["label"],
            "description": definition["description"],
            "kind": definition["kind"],
            "value": get_application_setting(key),
            "minimum": definition.get("minimum"),
            "maximum": definition.get("maximum"),
            "step": definition.get("step"),
            "choices": definition.get("choices", []),
            "applies": "next_request",
        }
        for key, definition in SETTING_DEFINITIONS.items()
    ]
