"""Read-only, privacy-bounded status replies for Orinoco's own runtime."""

import re

from orinoco.health_watchdog import read_health_state


_RUNTIME_STATUS_INTENT = re.compile(
    r"\b(?:orinoco|my ai server|our ai server|ai server|assistant server)\b.{0,50}\b"
    r"(?:status|running|healthy|working|up|down|performance|health)\b"
    r"|\b(?:how is|is)\s+(?:my|our)\s+(?:orinoco|ai server)\b",
    re.IGNORECASE,
)

_COMPONENT_LABELS = {
    "web": "Web application",
    "model_readiness": "Model readiness",
    "database": "Database",
    "disk_space": "Disk space",
    "discord_gateway": "Discord gateway",
    "discord_queue": "Discord queue",
    "backup_scheduler": "Backup scheduler",
}
_STATUS_LABELS = {
    "healthy": "healthy",
    "degraded": "degraded",
    "unhealthy": "unhealthy",
    "unknown": "unknown or stale",
}


def is_orinoco_runtime_status_request(message: str) -> bool:
    """Recognise questions about this Orinoco instance, not customer game servers."""
    return bool(_RUNTIME_STATUS_INTENT.search(message))


def format_orinoco_runtime_status() -> str:
    """Report fresh allowlisted watchdog observations; never infer unsupported metrics."""
    report = read_health_state()
    status = _STATUS_LABELS.get(report.get("status"), "unknown")
    lines = [f"Orinoco runtime health: {status}."]
    for component in report.get("components", []):
        label = _COMPONENT_LABELS.get(component.get("name"))
        if label:
            state = _STATUS_LABELS.get(component.get("status"), "unknown")
            lines.append(f"- {label}: {state}.")
    if len(lines) == 1:
        lines.append("No fresh runtime health checks are available yet.")
    return "\n".join(lines)
