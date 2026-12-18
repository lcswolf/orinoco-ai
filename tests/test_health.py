from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from orinoco import main
from orinoco.health import aggregate_health
from orinoco.main import app

client = TestClient(app)


def test_health_endpoint_returns_ok() -> None:
    response = client.get("/healthz")

    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert response.json()["service"] == "orinoco"
    assert response.json()["version"] == main.APP_VERSION
    assert response.json()["build"] == main.BUILD_ID


def test_admin_health_ui_includes_container_resource_metrics():
    response = client.get("/")
    script = client.get("/static/app.js")

    assert response.status_code == 200
    assert script.status_code == 200
    assert 'resources: "Container resources"' in script.text
    assert "CPU allocation:" in script.text
    assert "CPU usage:" in script.text
    assert "Memory:" in script.text
    assert "formatHealthBytes" in script.text


def test_root_endpoint_serves_orinoco_application() -> None:
    response = client.get("/")

    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert "Orinoco" in response.text


def test_ready_endpoint_returns_ready_when_model_is_present(monkeypatch) -> None:
    async def ready_status() -> dict[str, str]:
        return {
            "status": "ready",
            "service": "orinoco",
            "model": "qwen2.5:1.5b",
        }

    monkeypatch.setattr(main, "get_ollama_readiness", ready_status)

    response = client.get("/readyz")

    assert response.status_code == 200
    assert response.json()["status"] == "ready"


def test_ready_endpoint_returns_503_when_model_is_missing(monkeypatch) -> None:
    async def missing_status() -> dict[str, str]:
        return {
            "status": "model_missing",
            "service": "orinoco",
            "model": "qwen2.5:1.5b",
        }

    monkeypatch.setattr(main, "get_ollama_readiness", missing_status)

    response = client.get("/readyz")

    assert response.status_code == 503
    assert response.json()["status"] == "model_missing"


def test_root_serves_custom_orinoco_interface() -> None:
    response = client.get("/")

    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert "Hello! my little nugget" in response.text
    assert "/static/app.css" in response.text
    assert "/static/app.js" in response.text


def test_static_assets_are_served() -> None:
    css = client.get("/static/app.css")
    js = client.get("/static/app.js")

    assert css.status_code == 200
    assert ".app-shell" in css.text
    assert js.status_code == 200
    assert "/readyz" in js.text



def test_settings_and_memory_controls_exist_in_custom_interface() -> None:
    response = client.get("/")
    required_ids = (
        'id="settings-dialog"',
        'id="settings-close"',
        'id="password-form"',
        'id="admin-tools"',
        'id="admin-user-list"',
        'id="personal-memories"',
        'id="memory-form"',
        'id="memory-list"',
    )
    for element_id in required_ids:
        assert element_id in response.text


def test_browser_security_headers_are_applied_to_app_and_static_assets() -> None:
    """Static UI and API responses should carry the same restrictive browser policy."""
    for path in ("/", "/healthz", "/static/app.js"):
        response = client.get(path)
        assert response.headers["x-content-type-options"] == "nosniff"
        assert response.headers["x-frame-options"] == "DENY"
        assert response.headers["referrer-policy"] == "strict-origin-when-cross-origin"
        assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
        assert "script-src 'self'" in response.headers["content-security-policy"]



def test_oversized_declared_request_body_is_rejected_before_parsing(monkeypatch) -> None:
    """The app rejects an oversized request before a route attempts to parse it."""
    monkeypatch.setattr(
        "orinoco.runtime_settings._active_settings",
        {"limits.request_body_bytes": 1024 * 1024},
    )
    response = client.post(
        "/api/auth/logout",
        headers={"Content-Length": str(2 * 1024 * 1024)},
    )

    assert response.status_code == 413
    assert "size limit" in response.json()["detail"]


def test_oversized_chunked_request_body_is_rejected(monkeypatch) -> None:
    """The app also enforces the body cap when a request omits Content-Length."""
    monkeypatch.setattr(
        "orinoco.runtime_settings._active_settings",
        {"limits.request_body_bytes": 1024},
    )

    # A generator makes httpx stream the request rather than precomputing its
    # Content-Length, exercising the chunked/no-length middleware path.
    response = client.post(
        "/api/auth/logout",
        content=(chunk for chunk in (b"x" * 600, b"y" * 600)),
    )

    assert response.status_code == 413
    assert "size limit" in response.json()["detail"]


def test_container_resources_are_detected_at_application_startup() -> None:
    """The web application caches resource limits before serving requests."""
    assert main.RESOURCE_PROFILE.cpu_count >= 1
    assert main.AI_THREAD_COUNT >= 1
    assert main.AI_THREAD_COUNT <= main.RESOURCE_PROFILE.cpu_count



NOW = datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc)


def health_observation(name="database", status="pass", observed_at=None):
    return {
        "name": name,
        "status": status,
        "observed_at": (observed_at or NOW).isoformat(),
        "summary": "this free-form field must not be copied",
        "secret": "must-not-leak",
    }


def test_aggregate_health_returns_healthy_and_drops_untrusted_metadata():
    result = aggregate_health(
        [health_observation(), health_observation("model", "healthy")],
        now=NOW,
    )

    assert result["status"] == "healthy"
    assert [item["name"] for item in result["components"]] == ["database", "model"]
    assert "secret" not in str(result)
    assert "summary" not in str(result)


def test_aggregate_health_preserves_only_bounded_discord_queue_metrics():
    observation = health_observation("worker.discord_queue")
    observation.update({
        "queue_depth": 4,
        "oldest_wait_seconds": 125.0,
        "processing_seconds": 8.0,
        "message": "PRIVATE_CONTENT",
        "user_id": "PRIVATE_USER",
    })
    result = aggregate_health([observation], now=NOW)
    component = result["components"][0]
    assert component["queue_depth"] == 4
    assert component["oldest_wait_seconds"] == 125.0
    assert component["processing_seconds"] == 8.0
    assert "message" not in component
    assert "user_id" not in component


def test_aggregate_health_preserves_only_backup_cycle_ages():
    observation = health_observation("backup_cycle")
    observation.update({
        "last_success_age_seconds": 3600,
        "last_attempt_age_seconds": 120,
        "last_error": "PRIVATE_ERROR",
        "backup_path": "/private/path",
    })
    component = aggregate_health([observation], now=NOW)["components"][0]
    assert component["last_success_age_seconds"] == 3600
    assert component["last_attempt_age_seconds"] == 120
    assert "last_error" not in component
    assert "backup_path" not in component



def test_aggregate_health_distinguishes_degraded_and_unhealthy():
    assert aggregate_health([health_observation(status="warning")], now=NOW)["status"] == "degraded"
    assert aggregate_health([health_observation(status="fail")], now=NOW)["status"] == "unhealthy"


def test_stale_and_future_observations_are_unknown():
    stale = NOW - timedelta(seconds=121)
    future = NOW + timedelta(seconds=1)
    result = aggregate_health(
        [health_observation("stale", observed_at=stale), health_observation("future", observed_at=future)],
        now=NOW,
    )

    assert result["status"] == "unknown"
    assert all(item["status"] == "unknown" for item in result["components"])


def test_mixed_healthy_and_unknown_is_degraded():
    result = aggregate_health(
        [health_observation(), {"name": "worker", "status": "pass", "observed_at": "not-a-date"}],
        now=NOW,
    )

    assert result["status"] == "degraded"
    assert result["components"][1]["status"] == "unknown"


def test_invalid_observations_are_ignored_and_empty_is_unknown():
    result = aggregate_health([None, {}, {"name": "", "status": "pass"}], now=NOW)
    assert result["status"] == "unknown"


def test_naive_observation_timestamp_is_unknown():
    result = aggregate_health(
        [{"name": "worker", "status": "pass", "observed_at": "2026-11-29T12:00:00"}],
        now=NOW,
    )

    assert result["status"] == "unknown"


@pytest.mark.parametrize("value", [0, -1, 86401, True, 1.5])
def test_invalid_freshness_window_is_rejected(value):
    with pytest.raises(ValueError):
        aggregate_health([], now=NOW, max_age_seconds=value)


def test_naive_current_time_is_rejected():
    with pytest.raises(ValueError):
        aggregate_health([], now=datetime(2026, 11, 29, 12, 0))


def test_known_failure_remains_unhealthy_even_if_another_check_is_unknown():
    result = aggregate_health(
        [health_observation(status="fail"), {"name": "worker", "status": "pass", "observed_at": "bad"}],
        now=NOW,
    )
    assert result["status"] == "unhealthy"


def test_component_limit_is_reported_as_incomplete():
    observations = [health_observation(f"component-{index}") for index in range(101)]
    result = aggregate_health(observations, now=NOW)

    assert result["status"] == "degraded"
    assert result["components_truncated"] is True
    assert len(result["components"]) == 100


def test_component_names_are_restricted_to_safe_identifiers():
    result = aggregate_health(
        [{"name": "database\\nsecret", "status": "pass", "observed_at": NOW.isoformat()}],
        now=NOW,
    )
    assert result["status"] == "unknown"
    assert result["components"] == []



def test_aggregate_health_preserves_bounded_worker_process_age_only():
    observation = health_observation("worker.discord")
    observation.update({
        "process_started_at": (NOW - timedelta(seconds=30)).isoformat(),
        "process_age_seconds": 30,
        "restart_count": 999,
        "command": "must-not-leak",
    })
    component = aggregate_health([observation], now=NOW)["components"][0]
    assert component["process_age_seconds"] == 30
    assert component["process_started_at"] == (NOW - timedelta(seconds=30)).isoformat()
    assert "restart_count" not in component
    assert "command" not in component


def test_aggregate_health_rejects_invalid_worker_process_age():
    observation = health_observation("worker.discord")
    observation.update({
        "process_started_at": (NOW + timedelta(seconds=1)).isoformat(),
        "process_age_seconds": -1,
    })
    component = aggregate_health([observation], now=NOW)["components"][0]
    assert "process_age_seconds" not in component
    assert "process_started_at" not in component


def test_admin_health_ui_displays_worker_process_uptime():
    from pathlib import Path

    script = Path("orinoco/static/app.js").read_text(encoding="utf-8")
    assert "component.process_age_seconds" in script
    assert "Current process uptime:" in script


def test_aggregate_health_preserves_bounded_worker_restart_metrics():
    observation = health_observation("worker.discord")
    observation.update({
        "process_started_at": (NOW - timedelta(seconds=600)).isoformat(),
        "process_age_seconds": 600,
        "restart_count_15m": 2,
        "stable_seconds": 600,
        "raw_restart_history": ["private"],
    })
    component = aggregate_health([observation], now=NOW)["components"][0]
    assert component["restart_count_15m"] == 2
    assert component["stable_seconds"] == 600
    assert "raw_restart_history" not in component


def test_stale_worker_observation_does_not_expose_old_process_metrics():
    stale = NOW - timedelta(seconds=121)
    observation = health_observation("worker.discord", observed_at=stale)
    observation.update({
        "process_started_at": (NOW - timedelta(hours=1)).isoformat(),
        "process_age_seconds": 3600,
        "restart_count_15m": 2,
        "stable_seconds": 3600,
    })
    component = aggregate_health([observation], now=NOW)["components"][0]
    assert component["status"] == "unknown"
    assert "process_age_seconds" not in component
    assert "restart_count_15m" not in component
    assert "stable_seconds" not in component


def test_health_aggregation_allows_only_bounded_cpu_utilisation():
    from orinoco.health import aggregate_health

    observation = {
        "name": "resources",
        "status": "pass",
        "observed_at": datetime(2026, 12, 1, 12, tzinfo=timezone.utc).isoformat(),
        "cpu_usage_percent": 73.4,
        "cpu_capacity": 1.5,
        "cpu_usage_detail": "private",
    }
    component = aggregate_health([observation], now=datetime(2026, 12, 1, 12, tzinfo=timezone.utc))["components"][0]
    assert component["cpu_usage_percent"] == 73.4
    assert component["cpu_capacity"] == 1.5
    assert "cpu_usage_detail" not in component


def test_admin_health_ui_includes_24_hour_resource_history():
    from pathlib import Path

    html = Path("orinoco/static/index.html").read_text(encoding="utf-8")
    script = Path("orinoco/static/app.js").read_text(encoding="utf-8")
    styles = Path("orinoco/static/app.css").read_text(encoding="utf-8")
    assert 'id="admin-health-history"' in html
    assert "resource_history" in script
    assert "CPU utilisation" in script
    assert "Memory utilisation" in script
    assert "admin-health-history-bars" in styles
