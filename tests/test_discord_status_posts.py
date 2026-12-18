"""Resource-aware scheduling tests for Discord status-post refreshes."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import orinoco.discord.status_posts as status_posts


def test_status_scheduler_uses_host_pressure_and_fresh_discord_queue(monkeypatch):
    now = datetime.now(UTC)
    monkeypatch.setattr(
        status_posts,
        "detect_resources",
        lambda: SimpleNamespace(
            cpu_count=4,
            memory_current_bytes=960,
            memory_limit_bytes=1000,
        ),
    )
    monkeypatch.setattr(status_posts.os, "getloadavg", lambda: (3.8, 2.0, 1.0))
    monkeypatch.setattr(
        status_posts,
        "read_heartbeat",
        lambda _name: {
            "observed_at": now.isoformat(),
            "queue_depth": 10,
            "oldest_wait_seconds": 300,
        },
    )

    metrics = status_posts._scheduler_metrics()
    assert metrics["cpu_pressure_ratio"] == 0.95
    assert metrics["memory_pressure_ratio"] == 0.96
    assert metrics["support_queue_depth"] == 10
    assert metrics["support_queue_oldest_seconds"] == 300
    assert status_posts.should_defer_status_work()


def test_status_scheduler_defers_on_critical_support_queue_age(monkeypatch):
    now = datetime.now(UTC)
    monkeypatch.setattr(
        status_posts,
        "detect_resources",
        lambda: SimpleNamespace(
            cpu_count=4,
            memory_current_bytes=100,
            memory_limit_bytes=1000,
        ),
    )
    monkeypatch.setattr(status_posts.os, "getloadavg", lambda: (0.1, 0.1, 0.1))
    monkeypatch.setattr(
        status_posts,
        "read_heartbeat",
        lambda _name: {
            "observed_at": now.isoformat(),
            "queue_depth": 1,
            "oldest_wait_seconds": 1200,
        },
    )

    assert status_posts.should_defer_status_work()


def test_stale_or_missing_support_queue_heartbeat_is_not_trusted(monkeypatch):
    old = datetime.now(UTC) - timedelta(minutes=3)
    monkeypatch.setattr(
        status_posts,
        "detect_resources",
        lambda: SimpleNamespace(
            cpu_count=4,
            memory_current_bytes=100,
            memory_limit_bytes=1000,
        ),
    )
    monkeypatch.setattr(status_posts.os, "getloadavg", lambda: (0.1, 0.1, 0.1))
    monkeypatch.setattr(
        status_posts,
        "read_heartbeat",
        lambda _name: {
            "observed_at": old.isoformat(),
            "queue_depth": 99,
            "oldest_wait_seconds": 5000,
        },
    )

    metrics = status_posts._scheduler_metrics()
    assert metrics["support_queue_depth"] == 0
    assert metrics["support_queue_oldest_seconds"] == 0
    assert not status_posts.should_defer_status_work()


def test_missing_queue_heartbeat_does_not_break_status_scheduler(monkeypatch):
    monkeypatch.setattr(
        status_posts,
        "detect_resources",
        lambda: SimpleNamespace(
            cpu_count=4,
            memory_current_bytes=100,
            memory_limit_bytes=1000,
        ),
    )
    monkeypatch.setattr(status_posts.os, "getloadavg", lambda: (0.1, 0.1, 0.1))

    def unavailable(_name):
        raise OSError("heartbeat unavailable")

    monkeypatch.setattr(status_posts, "read_heartbeat", unavailable)
    assert not status_posts.should_defer_status_work()
