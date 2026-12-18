"""Tests for privacy-safe persisted inference effort metrics."""

from orinoco.db import CURRENT_SCHEMA_VERSION, initialise_database
from orinoco.performance import record_generation, recent_performance


def test_effort_metadata_is_persisted_without_chat_content(tmp_path):
    database = tmp_path / "performance-effort.sqlite3"
    initialise_database(database)

    record_generation(
        {
            "timestamp": "2026-12-18T14:10:00+00:00",
            "model": "qwen3:4b-instruct",
            "effort": "deep",
            "effort_reason": "customer_requested_deeper_answer",
            "effort_downgraded": False,
            "generation_token_budget": 512,
            "reply_tokens": 220,
            "wall_time_ms": 12500.0,
            "prompt": "must never be persisted",
            "answer": "must never be persisted",
        },
        database_path=database,
    )

    result = recent_performance(database_path=database)
    assert result["sample_count"] == 1
    sample = result["recent"][0]
    assert sample["effort"] == "deep"
    assert sample["effort_reason"] == "customer_requested_deeper_answer"
    assert sample["effort_downgraded"] == 0
    assert sample["generation_token_budget"] == 512
    assert "prompt" not in sample
    assert "answer" not in sample


def test_existing_performance_schema_is_upgraded_additively(tmp_path):
    import sqlite3

    database = tmp_path / "performance-old.sqlite3"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """
            CREATE TABLE performance_samples (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL, model TEXT, prompt_tokens INTEGER,
                reply_tokens INTEGER, prompt_eval_ms REAL, generation_ms REAL,
                total_model_ms REAL, wall_time_ms REAL, tokens_per_second REAL,
                inference_threads INTEGER, cpu_percent REAL, cpu_count INTEGER
            )
            """
        )
        connection.execute(
            """INSERT INTO performance_samples
            (timestamp, model, prompt_tokens, reply_tokens, wall_time_ms)
            VALUES (?, ?, ?, ?, ?)""",
            ("2026-12-17T10:00:00+00:00", "qwen3:4b-instruct", 100, 40, 1200.0),
        )
        connection.execute("PRAGMA user_version = 28")

    initialise_database(database)

    with sqlite3.connect(database) as connection:
        columns = {row[1] for row in connection.execute("PRAGMA table_info(performance_samples)")}
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        historical = connection.execute(
            "SELECT timestamp, model, reply_tokens FROM performance_samples"
        ).fetchone()
    assert {"effort", "effort_reason", "effort_downgraded", "generation_token_budget"} <= columns
    assert version == CURRENT_SCHEMA_VERSION
    assert historical == ("2026-12-17T10:00:00+00:00", "qwen3:4b-instruct", 40)
