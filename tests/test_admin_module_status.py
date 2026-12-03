"""Tests for safe, secret-free administrator module status summaries."""

from orinoco.admin.routes import _environment_enabled, _module_status


def test_environment_flags_use_explicit_boolean_values(monkeypatch) -> None:
    monkeypatch.delenv("TEST_MODULE_FLAG", raising=False)
    assert _environment_enabled("TEST_MODULE_FLAG") is False
    assert _environment_enabled("TEST_MODULE_FLAG", True) is True
    monkeypatch.setenv("TEST_MODULE_FLAG", "TRUE")
    assert _environment_enabled("TEST_MODULE_FLAG") is True
    monkeypatch.setenv("TEST_MODULE_FLAG", "perhaps")
    assert _environment_enabled("TEST_MODULE_FLAG") is False


def test_module_status_distinguishes_disabled_and_missing_configuration() -> None:
    disabled = _module_status("Discord", "Text worker", False, configured=False)
    incomplete = _module_status("Discord", "Text worker", True, configured=False)
    assert disabled["state"] == "disabled"
    assert incomplete["state"] == "needs_configuration"
    assert incomplete["requires_restart"] is True
    assert incomplete["control_plane"] == "Orinoco admin settings"


def test_module_status_never_returns_environment_values_or_credentials() -> None:
    status = _module_status("Discord", "Text worker", True, configured=True)
    assert status == {
        "name": "Discord",
        "description": "Text worker",
        "state": "enabled",
        "control_plane": "Orinoco admin settings",
        "requires_restart": True,
    }
    assert "token" not in status
    assert "secret" not in status


def test_unimplemented_modules_are_not_reported_as_enabled() -> None:
    status = _module_status("Voice", "Not ready", True, implemented=False)
    assert status["state"] == "not_implemented"
