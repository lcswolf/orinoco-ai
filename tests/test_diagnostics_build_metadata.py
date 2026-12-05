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
