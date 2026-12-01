"""Small in-memory, privacy-safe recent model performance history."""
from __future__ import annotations

from collections import deque
from threading import Lock
from typing import Any

_RECENT_LIMIT = 20
_recent: deque[dict[str, Any]] = deque(maxlen=_RECENT_LIMIT)
_guard = Lock()


def record_generation(metrics: dict[str, Any] | None) -> None:
    """Retain only validated model timing/count metadata; never prompts or replies."""
    if not isinstance(metrics, dict):
        return
    allowed = (
        "timestamp", "model", "prompt_tokens", "reply_tokens", "prompt_eval_ms",
        "generation_ms", "total_model_ms", "wall_time_ms", "tokens_per_second",
        "inference_threads", "cpu_percent", "cpu_count",
    )
    record: dict[str, Any] = {}
    for key in allowed:
        value = metrics.get(key)
        if key in {"timestamp", "model"}:
            if isinstance(value, str):
                record[key] = value[:100]
        elif value is None or (
            isinstance(value, (int, float)) and not isinstance(value, bool)
            and 0 <= value <= (
                100 if key == "cpu_percent" else
                64 if key == "inference_threads" else
                256 if key == "cpu_count" else
                10_000_000_000
            )
            and (key not in {"inference_threads", "cpu_count"} or isinstance(value, int))
            and (key not in {"cpu_count", "inference_threads"} or value >= 1)
        ):
            record[key] = value
    if "timestamp" not in record:
        return
    with _guard:
        _recent.append(record)


def recent_performance() -> dict[str, Any]:
    """Return a snapshot and simple averages for the admin console."""
    with _guard:
        items = [dict(item) for item in _recent]
    speeds = [item["tokens_per_second"] for item in items if isinstance(item.get("tokens_per_second"), (int, float))]
    durations = [item["wall_time_ms"] for item in items if isinstance(item.get("wall_time_ms"), (int, float))]
    return {
        "sample_count": len(items),
        "window_size": _RECENT_LIMIT,
        "average_tokens_per_second": round(sum(speeds) / len(speeds), 2) if speeds else None,
        "average_reply_ms": round(sum(durations) / len(durations), 2) if durations else None,
        "recent": items[-_RECENT_LIMIT:],
    }


def clear_for_tests() -> None:
    """Clear process-local measurements for isolated tests."""
    with _guard:
        _recent.clear()
