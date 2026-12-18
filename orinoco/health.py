"""Provider-neutral health observation and aggregation primitives.

This module deliberately performs no I/O. Individual monitors report bounded,
timestamped observations; the aggregator applies freshness rules and produces
one safe overall state for the admin health view.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import re
from typing import Any, Literal

HealthState = Literal["healthy", "degraded", "unhealthy", "unknown"]
_COMPONENT_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,63}")
_SOURCE_STATES: dict[str, HealthState] = {
    "pass": "healthy",
    "healthy": "healthy",
    "warning": "degraded",
    "degraded": "degraded",
    "fail": "unhealthy",
    "unhealthy": "unhealthy",
}


def _parse_timestamp(value: object) -> datetime | None:
    """Parse an ISO-8601 timestamp only when it includes an explicit timezone."""
    if not isinstance(value, str) or not value or len(value) > 64:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed.astimezone(timezone.utc)


def aggregate_health(
    observations: list[dict[str, Any]],
    *,
    now: datetime | None = None,
    max_age_seconds: int = 120,
) -> dict[str, Any]:
    """Aggregate bounded component observations without treating stale data as healthy.

    Each observation requires a component name, a known status and a timezone-aware
    observed_at timestamp. Invalid or stale observations become unknown. No source
    summary, exception, credential or arbitrary metadata is copied into the result.
    """
    if not isinstance(observations, list):
        raise TypeError("observations must be a list")
    if not isinstance(max_age_seconds, int) or isinstance(max_age_seconds, bool) or not 1 <= max_age_seconds <= 86400:
        raise ValueError("max_age_seconds must be between 1 and 86400")
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None or current.utcoffset() is None:
        raise ValueError("now must include a timezone")
    current = current.astimezone(timezone.utc)
    oldest_allowed = current - timedelta(seconds=max_age_seconds)

    components: list[dict[str, Any]] = []
    truncated = len(observations) > 100
    for item in observations[:100]:
        if not isinstance(item, dict):
            continue
        name = item.get("name")
        if not isinstance(name, str) or not _COMPONENT_NAME.fullmatch(name):
            continue
        source_status = item.get("status")
        timestamp = _parse_timestamp(item.get("observed_at"))
        state = _SOURCE_STATES.get(source_status) if isinstance(source_status, str) else None
        if state is None or timestamp is None or timestamp > current or timestamp < oldest_allowed:
            state = "unknown"
        component = {
            "name": name,
            "status": state,
            "observed_at": timestamp.isoformat() if timestamp is not None else "",
        }
        if name.startswith("worker."):
            process_started = _parse_timestamp(item.get("process_started_at"))
            process_age = item.get("process_age_seconds")
            if (
                state != "unknown"
                and process_started is not None
                and process_started <= current
                and timestamp is not None
                and process_started <= timestamp
                and isinstance(process_age, int)
                and not isinstance(process_age, bool)
                and 0 <= process_age <= 365 * 24 * 60 * 60
            ):
                component["process_started_at"] = process_started.isoformat()
                component["process_age_seconds"] = process_age
            restart_count = item.get("restart_count_15m")
            stable_seconds = item.get("stable_seconds")
            if state != "unknown" and isinstance(restart_count, int) and not isinstance(restart_count, bool) and 0 <= restart_count <= 32:
                component["restart_count_15m"] = restart_count
            if state != "unknown" and isinstance(stable_seconds, int) and not isinstance(stable_seconds, bool) and 0 <= stable_seconds <= 365 * 24 * 60 * 60:
                component["stable_seconds"] = stable_seconds
        if name == "backup_cycle":
            for key in ("last_success_age_seconds", "last_attempt_age_seconds"):
                value = item.get(key)
                if (
                    isinstance(value, int)
                    and not isinstance(value, bool)
                    and 0 <= value <= 365 * 24 * 60 * 60
                ):
                    component[key] = value
        if name == "worker.discord_queue":
            for key in ("queue_depth", "oldest_wait_seconds", "processing_seconds"):
                value = item.get(key)
                if (
                    isinstance(value, (int, float))
                    and not isinstance(value, bool)
                    and 0 <= value <= 86400
                ):
                    component[key] = value
        if name == "resources":
            cpu_count = item.get("cpu_count")
            if isinstance(cpu_count, int) and not isinstance(cpu_count, bool) and 1 <= cpu_count <= 4096:
                component["cpu_count"] = cpu_count
            for key in ("memory_limit_bytes", "memory_current_bytes", "memory_available_bytes"):
                value = item.get(key)
                if (
                    isinstance(value, int)
                    and not isinstance(value, bool)
                    and 0 <= value <= (1 << 60)
                ):
                    component[key] = value
            cpu_capacity = item.get("cpu_capacity")
            if (
                isinstance(cpu_capacity, (int, float))
                and not isinstance(cpu_capacity, bool)
                and 0.01 <= cpu_capacity <= 4096
            ):
                component["cpu_capacity"] = round(float(cpu_capacity), 2)
            cpu_usage = item.get("cpu_usage_percent")
            if (
                isinstance(cpu_usage, (int, float))
                and not isinstance(cpu_usage, bool)
                and 0 <= cpu_usage <= 100
            ):
                component["cpu_usage_percent"] = round(float(cpu_usage), 1)
        components.append(component)

    states = {item["status"] for item in components}
    if "unhealthy" in states:
        overall: HealthState = "unhealthy"
    elif not states or states == {"unknown"}:
        overall = "unknown"
    elif "unknown" in states or "degraded" in states or truncated:
        overall = "degraded"
    else:
        overall = "healthy"

    return {
        "status": overall,
        "observed_at": current.isoformat(),
        "max_age_seconds": max_age_seconds,
        "components_truncated": truncated,
        "components": components,
    }
