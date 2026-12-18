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
            "processing_seconds": 150,
        },
    )

    metrics = status_posts._scheduler_metrics()
    assert metrics["cpu_pressure_ratio"] == 0.95
    assert metrics["memory_pressure_ratio"] == 0.96
    assert metrics["support_queue_depth"] == 10
    assert metrics["support_queue_oldest_seconds"] == 300
    assert metrics["support_processing_seconds"] == 150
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



def test_status_message_shows_last_successful_check_for_confirmed_online_state():
    now = datetime(2026, 12, 18, tzinfo=UTC)
    body = status_posts.format_status_post_message(
        "Minecraft",
        success=True,
        state="online",
        last_success_state="unknown",
        last_success_at=None,
        unavailable_reason="unavailable",
        now=now,
    )
    assert "**Game Panel process:** Running" in body
    assert "Online" not in body
    assert "Last confirmed Panel check: <t:" in body


def test_inconclusive_status_displays_last_confirmed_state_as_stale():
    now = datetime(2026, 12, 18, tzinfo=UTC)
    last_success = (now - timedelta(minutes=12)).isoformat()
    body = status_posts.format_status_post_message(
        "Minecraft",
        success=False,
        state="inconclusive",
        last_success_state="online",
        last_success_at=last_success,
        unavailable_reason="The Game Panel is temporarily unavailable.",
        now=now,
    )
    assert "**Current Panel check:** Temporarily unavailable" in body
    assert "Last confirmed Panel process state: Running (stale)" in body
    assert "Last confirmed Panel check: <t:" in body
    assert "This is not being treated as a stopped result." in body
    assert "**Game Panel process:** Stopped" not in body


def test_first_inconclusive_status_does_not_invent_a_last_success():
    now = datetime(2026, 12, 18, tzinfo=UTC)
    body = status_posts.format_status_post_message(
        "Minecraft",
        success=False,
        state="inconclusive",
        last_success_state="unknown",
        last_success_at=None,
        unavailable_reason="No confirmed status was returned.",
        now=now,
    )
    assert "Last confirmed Panel check: not yet available" in body
    assert "Temporarily unavailable" in body
    assert "Stopped" not in body


def test_status_message_neutralises_mentions_and_control_characters():
    now = datetime(2026, 12, 18, tzinfo=UTC)
    body = status_posts.format_status_post_message(
        "@everyone\nServer",
        success=True,
        state="online",
        last_success_state="unknown",
        last_success_at=None,
        unavailable_reason="unavailable",
        now=now,
    )
    assert "@everyone" not in body
    assert "Server" in body
    assert "\r" not in body



def test_status_scheduler_defers_when_support_queue_is_deep_even_before_critical_age(monkeypatch):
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
            "queue_depth": 8,
            "oldest_wait_seconds": 30,
        },
    )

    assert status_posts.should_defer_status_work()



def test_status_scheduler_defers_during_a_long_running_support_request(monkeypatch):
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
            "queue_depth": 0,
            "oldest_wait_seconds": 0,
            "processing_seconds": 300,
        },
    )

    metrics = status_posts._scheduler_metrics()
    assert metrics["support_processing_seconds"] == 300
    assert status_posts.should_defer_status_work()



def test_status_scheduler_defers_when_support_processing_is_prolonged(monkeypatch):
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
            "oldest_wait_seconds": 1,
            "processing_seconds": 300,
        },
    )
    assert status_posts.should_defer_status_work()



def test_server_name_sanitiser_removes_line_and_control_injection():
    assert status_posts.sanitize_status_server_name(
        "@everyone\nFake status\x00"
    ) == "@everyone Fake status"
    assert status_posts.sanitize_status_server_name(None) == "Game server"
    assert len(status_posts.sanitize_status_server_name("x" * 200)) == 100
