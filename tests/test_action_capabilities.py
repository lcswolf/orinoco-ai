"""Tests for Orinoco's application-owned capability registry."""

from orinoco.actions.capabilities import format_capability_guidance, get_capabilities, get_capability


def test_registry_does_not_claim_customer_server_mutations_are_available():
    power = get_capability("pterodactyl.server_power")
    assert power is not None
    assert power["status"] == "disabled"
    assert power["implementation_status"] == "implemented"
    assert power["mode"] == "mutating"
    assert power["enabled"] is False
    assert power["confirmation_required"] is True


def test_registry_reports_read_only_customer_server_scope():
    resources = get_capability("hosting.server_resources")
    assert resources is not None
    assert resources["mode"] == "read_only"
    assert resources["requires_linked_account"] is True


def test_capability_registry_is_defensive_and_prompt_guidance_is_explicit():
    items = get_capabilities()
    items[0]["label"] = "tampered"
    assert get_capabilities()[0]["label"] != "tampered"
    guidance = format_capability_guidance()
    assert "NOT AVAILABLE" in guidance
    assert "separate verification check passed" in guidance
    assert get_capability("model.created.action") is None


def test_registry_distinguishes_implemented_but_disabled_from_available(tmp_path, monkeypatch):
    from orinoco.runtime_settings import reset_runtime_settings

    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(tmp_path / "capabilities.sqlite3"))
    monkeypatch.setenv("ENABLE_HOSTING_SUPPORT", "false")
    reset_runtime_settings()
    try:
        disabled = get_capability("hosting.server_resources")
        assert disabled is not None
        assert disabled["implementation_status"] == "implemented"
        assert disabled["status"] == "disabled"
        assert disabled["enabled"] is False

        monkeypatch.setenv("ENABLE_HOSTING_SUPPORT", "true")
        monkeypatch.setenv("ORINOCO_PTERODACTYL_URL", "https://panel.example")
        reset_runtime_settings()
        enabled = get_capability("hosting.server_resources")
        assert enabled is not None
        assert enabled["status"] == "available"
        assert enabled["enabled"] is True
    finally:
        reset_runtime_settings()


def test_power_actions_are_reported_disabled_until_operator_enables_them(tmp_path, monkeypatch):
    from orinoco.runtime_settings import reset_runtime_settings

    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(tmp_path / "power-capabilities.sqlite3"))
    monkeypatch.setenv("ENABLE_HOSTING_SUPPORT", "true")
    monkeypatch.setenv("ORINOCO_PTERODACTYL_URL", "https://panel.example")
    monkeypatch.setenv("ORINOCO_HOSTING_POWER_ACTIONS_ENABLED", "false")
    monkeypatch.setenv("ENABLE_DISCORD", "true")
    monkeypatch.setenv("ORINOCO_DISCORD_DM_SUPPORT_ENABLED", "true")
    import orinoco.discord.routes as discord_routes
    monkeypatch.setattr(discord_routes, "discord_integration_enabled", lambda: True)
    reset_runtime_settings()
    try:
        capability = get_capability("pterodactyl.server_power")
        assert capability is not None
        assert capability["implementation_status"] == "implemented"
        assert capability["status"] == "disabled"
        assert capability["enabled"] is False

        monkeypatch.setenv("ORINOCO_HOSTING_POWER_ACTIONS_ENABLED", "true")
        reset_runtime_settings()
        capability = get_capability("pterodactyl.server_power")
        assert capability is not None
        assert capability["status"] == "available"
        assert capability["enabled"] is True

        monkeypatch.setenv("ENABLE_HOSTING_SUPPORT", "false")
        reset_runtime_settings()
        capability = get_capability("pterodactyl.server_power")
        assert capability is not None
        assert capability["status"] == "disabled"
    finally:
        reset_runtime_settings()
