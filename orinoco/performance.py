"""Bounded, privacy-safe inference performance history shared across workers."""
from __future__ import annotations

import logging
from collections import deque
from pathlib import Path
from threading import Lock
from typing import Any

_RECENT_LIMIT = 20
_recent: deque[dict[str, Any]] = deque(maxlen=_RECENT_LIMIT)
_guard = Lock()
logger = logging.getLogger(__name__)


def _validated_record(metrics: dict[str, Any]) -> dict[str, Any]:
    """Copy only bounded operational metadata; never prompts, replies or identities."""
    allowed = (
        "timestamp", "model", "prompt_tokens", "reply_tokens", "prompt_eval_ms",
        "generation_ms", "total_model_ms", "wall_time_ms", "tokens_per_second",
        "inference_threads", "cpu_percent", "cpu_count", "effort", "effort_reason",
        "effort_downgraded", "generation_token_budget",
    )
    record: dict[str, Any] = {}
    for key in allowed:
        value = metrics.get(key)
        if key in {"timestamp", "model", "effort", "effort_reason"}:
            if isinstance(value, str):
                record[key] = value[:100]
        elif value is None or (
            isinstance(value, (int, float)) and not isinstance(value, bool)
            and 0 <= value <= (100 if key == "cpu_percent" else 64 if key == "inference_threads" else 256 if key == "cpu_count" else 1024 if key == "generation_token_budget" else 10_000_000_000)
            and (key not in {"inference_threads", "cpu_count"} or isinstance(value, int))
            and (key not in {"cpu_count", "inference_threads"} or value >= 1)
        ):
            record[key] = value
        elif key == "effort_downgraded" and isinstance(value, bool):
            record[key] = value
    return record


def record_generation(metrics: dict[str, Any] | None, *, database_path: Path | None = None) -> None:
    """Record a successful generation locally and, when configured, across workers."""
    if not isinstance(metrics, dict):
        return
    record = _validated_record(metrics)
    if "timestamp" not in record:
        return
    with _guard:
        _recent.append(record)
    if database_path is not None:
        try:
            from orinoco.db import record_performance_sample
            record_performance_sample(record, database_path=database_path)
        except Exception as exc:
            logger.warning("Could not persist inference performance sample (%s).", type(exc).__name__)


def recent_performance(*, database_path: Path | None = None) -> dict[str, Any]:
    """Return recent samples from shared storage, or the process-local test fallback."""
    if database_path is not None:
        try:
            from orinoco.db import list_performance_samples
            items = list_performance_samples(limit=_RECENT_LIMIT, database_path=database_path)
        except Exception as exc:
            logger.warning("Could not read shared inference performance history (%s).", type(exc).__name__)
            items = []
    else:
        with _guard:
            items = [dict(item) for item in _recent]
    speeds = [item["tokens_per_second"] for item in items if isinstance(item.get("tokens_per_second"), (int, float))]
    durations = [item["wall_time_ms"] for item in items if isinstance(item.get("wall_time_ms"), (int, float))]
    return {
        "sample_count": len(items), "window_size": _RECENT_LIMIT,
        "average_tokens_per_second": round(sum(speeds) / len(speeds), 2) if speeds else None,
        "average_reply_ms": round(sum(durations) / len(durations), 2) if durations else None,
        "recent": items[-_RECENT_LIMIT:],
    }


def clear_for_tests() -> None:
    """Clear process-local measurements for isolated tests."""
    with _guard:
        _recent.clear()
