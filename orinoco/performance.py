"""Bounded, privacy-safe model performance history shared by Orinoco processes."""
from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from orinoco.db import _database, get_database_path

_RECENT_LIMIT = 20
_NUMERIC_LIMITS = {
    "prompt_tokens": 10_000_000_000,
    "reply_tokens": 10_000_000_000,
    "prompt_eval_ms": 10_000_000_000,
    "generation_ms": 10_000_000_000,
    "total_model_ms": 10_000_000_000,
    "wall_time_ms": 10_000_000_000,
    "tokens_per_second": 10_000_000_000,
    "inference_threads": 64,
    "cpu_percent": 100,
    "cpu_count": 256,
}
_COLUMNS = ("timestamp", "model", *_NUMERIC_LIMITS)
_COLUMN_SQL = ", ".join(_COLUMNS)

def _validated_record(metrics: dict[str, Any]) -> dict[str, Any] | None:
    record: dict[str, Any] = {}
    timestamp = metrics.get("timestamp")
    if not isinstance(timestamp, str) or not timestamp.strip():
        return None
    record["timestamp"] = timestamp[:100]
    model = metrics.get("model")
    if isinstance(model, str):
        record["model"] = model[:100]
    for key, maximum in _NUMERIC_LIMITS.items():
        value = metrics.get(key)
        if (
            isinstance(value, (int, float))
            and not isinstance(value, bool)
            and 0 <= value <= maximum
            and (key not in {"inference_threads", "cpu_count"} or isinstance(value, int))
            and (key not in {"inference_threads", "cpu_count"} or value >= 1)
        ):
            record[key] = value
    return record

def record_generation(metrics: dict[str, Any] | None, *, database_path: Path | None = None) -> None:
    """Persist allowlisted metrics only; a storage fault must never interrupt inference."""
    if not isinstance(metrics, dict):
        return
    record = _validated_record(metrics)
    if record is None:
        return
    columns = [key for key in _COLUMNS if key in record]
    column_sql = ", ".join(columns)
    placeholder_sql = ", ".join("?" for _ in columns)
    statement = f"INSERT INTO model_performance_samples ({column_sql}) VALUES ({placeholder_sql})"
    try:
        with _database(database_path or get_database_path()) as connection:
            connection.execute(statement, [record[key] for key in columns])
            connection.execute(
                "DELETE FROM model_performance_samples WHERE id NOT IN "
                "(SELECT id FROM model_performance_samples ORDER BY id DESC LIMIT ?)",
                (_RECENT_LIMIT,),
            )
    except (OSError, sqlite3.Error, RuntimeError):
        return

def recent_performance(*, database_path: Path | None = None) -> dict[str, Any]:
    """Read recent samples written by any Orinoco process."""
    try:
        with _database(database_path or get_database_path()) as connection:
            rows = connection.execute(
                f"SELECT {_COLUMN_SQL} FROM model_performance_samples ORDER BY id DESC LIMIT ?",
                (_RECENT_LIMIT,),
            ).fetchall()
        items = [
            {key: value for key, value in dict(row).items() if value is not None}
            for row in reversed(rows)
        ]
    except (OSError, sqlite3.Error, RuntimeError):
        items = []
    speeds = [item["tokens_per_second"] for item in items if isinstance(item.get("tokens_per_second"), (int, float))]
    durations = [item["wall_time_ms"] for item in items if isinstance(item.get("wall_time_ms"), (int, float))]
    return {
        "sample_count": len(items),
        "window_size": _RECENT_LIMIT,
        "average_tokens_per_second": round(sum(speeds) / len(speeds), 2) if speeds else None,
        "average_reply_ms": round(sum(durations) / len(durations), 2) if durations else None,
        "recent": items,
    }

def clear_for_tests(*, database_path: Path | None = None) -> None:
    """Clear persisted samples for isolated tests."""
    try:
        with _database(database_path or get_database_path()) as connection:
            connection.execute("DELETE FROM model_performance_samples")
    except (OSError, sqlite3.Error, RuntimeError):
        return
