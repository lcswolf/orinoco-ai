"""Tests for the published runtime version and build diagnostics."""

from orinoco import diagnostics


def test_diagnostics_report_published_version_and_build(monkeypatch):
    monkeypatch.setenv("ORINOCO_VERSION", "0.1.0-beta.24")
    monkeypatch.setenv("ORINOCO_BUILD", "17089fe8b06263f22eb070cedfdd7f93b81a747a")
    monkeypatch.delenv("ORINOCO_COMMIT", raising=False)

    assert diagnostics._runtime_version() == "0.1.0-beta.24"
    runtime = diagnostics._safe_runtime_metadata()
    assert runtime["build"] == "17089fe8b06263f22eb070cedfdd7f93b81a747a"
    assert runtime["commit"] == "17089fe8b06263f22eb070cedfdd7f93b81a747a"


def test_diagnostics_fall_back_safely_for_invalid_build_metadata(monkeypatch):
    monkeypatch.setenv("ORINOCO_VERSION", "version=secret")
    monkeypatch.setenv("ORINOCO_BUILD", "token=secret")
    monkeypatch.delenv("ORINOCO_COMMIT", raising=False)

    assert diagnostics._runtime_version() == diagnostics.__version__
    runtime = diagnostics._safe_runtime_metadata()
    assert runtime["build"] is None
    assert runtime["commit"] is None


def test_diagnostics_report_the_shared_adaptive_controller_thread_count(monkeypatch):
    from types import SimpleNamespace

    from orinoco.resources import ResourceProfile

    monkeypatch.setattr(diagnostics, "check_database", lambda: {"name": "database", "status": "pass", "summary": "ok"})
    monkeypatch.setattr(diagnostics, "check_storage", lambda: [])
    async def ollama():
        return {"name": "ollama", "status": "pass", "summary": "ok"}
    monkeypatch.setattr(diagnostics, "check_ollama", ollama)
    monkeypatch.setattr(diagnostics, "detect_resources", lambda: ResourceProfile(4, None, None))
    monkeypatch.setattr(
        diagnostics,
        "get_shared_adaptive_cpu_controller",
        lambda *args: SimpleNamespace(threads=4),
    )
    monkeypatch.setattr(diagnostics, "_safe_configuration_summary", lambda **kwargs: {})
    from orinoco import performance
    monkeypatch.setattr(performance, "recent_performance", lambda **kwargs: {})

    import anyio
    result = anyio.run(diagnostics.run_diagnostics)

    assert result["resources"]["cpu_count"] == 4
    assert result["resources"]["ai_threads"] == 4
