"""Declarative registry of Orinoco-managed components.

This registry describes known components and their safe capabilities. It does not
execute installers, probes, shell commands, or privileged operations.
"""
from __future__ import annotations

from copy import deepcopy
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
    return [deepcopy(component) for component in _COMPONENTS]


def component_registry_snapshot(*, health_report: dict[str, Any] | None = None) -> dict[str, Any]:
    """Return registry metadata plus fresh, allowlisted watchdog observations."""
    from orinoco.runtime_settings import get_runtime_setting

    if health_report is None:
        try:
            from orinoco.health_watchdog import read_health_state
            health_report = read_health_state()
        except Exception:
            health_report = {}

    observations = health_report.get("components") if isinstance(health_report, dict) else []
    if not isinstance(observations, list):
        observations = []
    allowed_health: dict[str, tuple[str, ...]] = {
        "orinoco-core": ("web", "database", "disk_space", "resources"),
        "ollama": ("model_readiness",),
        "discord": ("worker.discord", "worker.discord_queue"),
        "hosting-monitoring": ("worker.hosting_monitoring",),
        "host-worker": (),
    }
    observed_by_name: dict[str, dict[str, Any]] = {}
    for observation in observations[:100]:
        if not isinstance(observation, dict):
            continue
        name = observation.get("name")
        state = observation.get("status")
        timestamp = observation.get("observed_at")
        if (
            isinstance(name, str)
            and isinstance(state, str)
            and state in {"healthy", "degraded", "unhealthy", "unknown"}
            and isinstance(timestamp, str)
            and bool(timestamp)
            and len(timestamp) <= 64
        ):
            observed_by_name[name] = {
                "status": state,
                "observed_at": timestamp,
            }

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
        names = allowed_health.get(component_id, ())
        matched = [observed_by_name[name] for name in names if name in observed_by_name]
        states = {entry["status"] for entry in matched}
        if not matched:
            item["health_state"] = "not-checked"
            item["last_checked_at"] = None
        elif len(matched) != len(names):
            item["health_state"] = "unknown"
            item["last_checked_at"] = max(entry["observed_at"] for entry in matched)
        elif "unhealthy" in states:
            item["health_state"] = "unhealthy"
            item["last_checked_at"] = max(entry["observed_at"] for entry in matched)
        elif "unknown" in states:
            item["health_state"] = "unknown"
            item["last_checked_at"] = max(entry["observed_at"] for entry in matched)
        elif "degraded" in states:
            item["health_state"] = "degraded"
            item["last_checked_at"] = max(entry["observed_at"] for entry in matched)
        else:
            item["health_state"] = "healthy"
            item["last_checked_at"] = max(entry["observed_at"] for entry in matched)
        item["health_observations"] = [
            {"name": name, **observed_by_name[name]}
            for name in names if name in observed_by_name
        ]
        components.append(item)
    return {"schema_version": 1, "components": components}
