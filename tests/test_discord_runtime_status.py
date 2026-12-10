"""Regression tests for Discord questions about Orinoco's own runtime."""

from orinoco.discord.runtime_status import (
    format_orinoco_runtime_status,
    is_orinoco_runtime_status_request,
)


def test_orinoco_runtime_status_phrasing_is_separate_from_customer_servers():
    assert is_orinoco_runtime_status_request("How is my ai server running")
    assert is_orinoco_runtime_status_request("Is Orinoco healthy?")
    assert not is_orinoco_runtime_status_request("How is my Minecraft server running")


def test_runtime_status_reports_fresh_allowlisted_health_only(monkeypatch):
    monkeypatch.setattr(
        "orinoco.discord.runtime_status.read_health_state",
        lambda: {
            "status": "degraded",
            "components": [
                {"name": "web", "status": "healthy"},
                {"name": "model_readiness", "status": "degraded"},
                {"name": "secret_token", "status": "healthy"},
            ],
        },
    )
    answer = format_orinoco_runtime_status()
    assert "Orinoco runtime health: degraded." in answer
    assert "Web application: healthy." in answer
    assert "Model readiness: degraded." in answer
    assert "secret_token" not in answer


def test_runtime_status_does_not_invent_metrics_when_health_is_unknown(monkeypatch):
    monkeypatch.setattr(
        "orinoco.discord.runtime_status.read_health_state",
        lambda: {"status": "unknown", "components": []},
    )
    answer = format_orinoco_runtime_status()
    assert "Orinoco runtime health: unknown or stale." in answer
    assert "No fresh runtime health checks are available yet." in answer
    assert "CPU" not in answer
    assert "RAM" not in answer
