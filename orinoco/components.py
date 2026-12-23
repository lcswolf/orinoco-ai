"""Declarative registry of Orinoco-managed components.

This registry describes known components and their safe capabilities. It does not
execute installers, probes, shell commands, or privileged operations.
"""
from __future__ import annotations

from typing import Any

_COMPONENTS: tuple[dict[str, Any], ...] = (
    {
        "id": "orinoco-core",
        "name": "Orinoco application",
        "purpose": "Main assistant web application and background workers.",
        "type": "core",
        "installation": "application-image",
        "installation_separate": False,
        "lifecycle": "core",
        "health_checks": ["application-health", "database", "storage"],
        "allowed_actions": ["view-status", "run-diagnostics"],
        "monitoring": "application-diagnostics",
    },
    {
        "id": "ollama",
        "name": "Ollama model service",
        "purpose": "Local model runtime used by Orinoco.",
        "type": "dependency",
        "installation": "operator-managed",
        "installation_separate": True,
        "lifecycle": "externally-managed",
        "health_checks": ["local-api", "selected-model-presence"],
        "allowed_actions": ["view-status", "run-read-only-check"],
        "monitoring": "application-diagnostics",
    },
    {
        "id": "discord",
        "name": "Discord integration",
        "purpose": "Optional Discord text and support integration.",
        "type": "integration",
        "installation": "orinoco-module",
        "installation_separate": True,
        "lifecycle": "optional",
        "health_checks": ["configuration", "worker-health"],
        "allowed_actions": ["view-status"],
        "monitoring": "worker-health",
    },
    {
        "id": "hosting-monitoring",
        "name": "Hosting monitoring",
        "purpose": "Consent-scoped, read-only customer hosting monitoring.",
        "type": "integration",
        "installation": "orinoco-module",
        "installation_separate": True,
        "lifecycle": "optional",
        "health_checks": ["configuration", "scheduler-health"],
        "allowed_actions": ["view-status"],
        "monitoring": "scheduler-health",
    },
    {
        "id": "host-worker",
        "name": "Host Worker",
        "purpose": "Separately installed, least-privilege host observations.",
        "type": "host-component",
        "installation": "separate-versioned-host-package",
        "installation_separate": True,
        "lifecycle": "planned",
        "health_checks": ["authenticated-pairing", "heartbeat", "service-timer"],
        "allowed_actions": [],
        "monitoring": "not-integrated",
    },
)


def list_component_manifests() -> list[dict[str, Any]]:
    """Return a defensive, secret-free copy of the trusted component manifests."""
    return [dict(component) for component in _COMPONENTS]


def component_registry_snapshot() -> dict[str, Any]:
    """Return declarative component metadata without claiming live health."""
    from orinoco.runtime_settings import get_runtime_setting

    configuration_keys = {
        "discord": "modules.discord",
        "hosting-monitoring": "modules.hosting_monitoring",
    }
    components: list[dict[str, Any]] = []
    for manifest in list_component_manifests():
        item = dict(manifest)
        component_id = item["id"]
        if component_id == "orinoco-core":
            item["configuration_state"] = "enabled"
        elif component_id in configuration_keys:
            try:
                enabled = get_runtime_setting(configuration_keys[component_id])
            except Exception:
                enabled = None
            item["configuration_state"] = (
                "enabled" if enabled is True else
                "disabled" if enabled is False else
                "unknown"
            )
        elif component_id == "host-worker":
            item["configuration_state"] = "not-integrated"
        else:
            item["configuration_state"] = "externally-managed"
        # Registry metadata is not a live health check. Keep the distinction
        # explicit until a trusted adapter supplies authenticated observations.
        item["health_state"] = "not-checked"
        item["last_checked_at"] = None
        components.append(item)
    return {"schema_version": 1, "components": components}
