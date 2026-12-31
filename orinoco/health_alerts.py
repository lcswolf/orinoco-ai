"""Bridge read-only watchdog observations to the administrator alert centre."""
from __future__ import annotations

from pathlib import Path
from typing import Any


def _health_alert_identity(name: object) -> str | None:
    """Map a fixed watchdog component name to the existing alert catalogue."""
    mapping = {
        "web": "web",
        "database": "database",
        "model_readiness": "llm",
        "disk_space": "storage",
        "resources": "performance",
        "backup_cycle": "backup",
        "worker.discord": "discord",
        "worker.discord_queue": "discord",
        "worker.backup_scheduler": "scheduler",
        "worker.hosting_monitoring": "scheduler",
    }
    return mapping.get(name) if isinstance(name, str) else None


def sync_health_alerts(
    observations: list[dict[str, Any]],
    *,
    database_path: Path,
) -> None:
    """Open/recover deduplicated alerts from fixed component state transitions.

    Unknown observations deliberately leave alert state unchanged. Only fixed
    identifiers and state are passed to the alert store; no observation metadata
    or customer data is copied.
    """
    from orinoco.db import list_operational_alerts, record_operational_alert

    active_alerts = list_operational_alerts(
        active_only=True,
        limit=100,
        database_path=database_path,
    )
    active_keys = {
        item.get("alert_key")
        for item in active_alerts
        if isinstance(item, dict) and isinstance(item.get("alert_key"), str)
    }

    for observation in observations[:20]:
        if not isinstance(observation, dict):
            continue
        component = _health_alert_identity(observation.get("name"))
        status = observation.get("status")
        if component is None or not isinstance(status, str) or status not in {"pass", "warning", "fail"}:
            continue
        desired_code = "unavailable" if status == "fail" else "degraded" if status == "warning" else None
        for code in ("unavailable", "degraded"):
            key = f"{component}.{code}"
            active = key in active_keys
            should_be_active = code == desired_code
            if should_be_active and not active:
                record_operational_alert(
                    key, code, component,
                    "critical" if code == "unavailable" else "warning",
                    True, database_path=database_path,
                )
                active_keys.add(key)
            elif active and not should_be_active:
                record_operational_alert(
                    key, code, component,
                    "critical" if code == "unavailable" else "warning",
                    False, database_path=database_path,
                )
                active_keys.discard(key)
