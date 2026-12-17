"""Regression tests for the separated workspace and focused settings navigation."""

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_personal_memories_have_a_dedicated_workspace_page() -> None:
    html = (ROOT / "orinoco" / "static" / "index.html").read_text(encoding="utf-8")
    script = (ROOT / "orinoco" / "static" / "app.js").read_text(encoding="utf-8")

    assert 'id="memories-view"' in html
    assert 'id="memory-form"' in html
    assert 'id="memory-search"' in html
    assert 'id="memory-source-filter"' in html
    assert 'id="memory-sort"' in html
    assert 'id="memory-list"' in html
    assert 'memoriesLink.addEventListener("click"' in script
    assert "showMemoriesView();" in script
    assert 'settingsDialog.showModal();\n  document.getElementById("personal-memories")' not in script


def test_account_settings_open_as_a_hub_with_individual_panels() -> None:
    html = (ROOT / "orinoco" / "static" / "index.html").read_text(encoding="utf-8")
    script = (ROOT / "orinoco" / "static" / "app.js").read_text(encoding="utf-8")

    assert 'id="settings-hub"' in html
    assert 'id="settings-back"' in html
    for panel in (
        "preferences",
        "discord-settings",
        "hosting-settings",
        "password-settings",
        "admin-tools",
        "admin-identity-tools",
        "admin-persona-tools",
    ):
        assert f'data-settings-panel="{panel}"' in html
        assert f'data-settings-open="{panel}"' in html
    assert "function showSettingsPanel(panelId)" in script
    assert 'document.getElementById("settings-back").addEventListener("click", showSettingsHub)' in script
    assert 'if (panelId.startsWith("admin-") && currentUser.role !== "admin") return;' in script


def test_memory_navigation_and_settings_are_separate_from_admin_tools() -> None:
    html = (ROOT / "orinoco" / "static" / "index.html").read_text(encoding="utf-8")
    assert 'id="memories-link" href="#memories"' in html
    assert 'id="settings-dialog"' in html
    assert 'id="personal-memories"' in html
    assert 'id="personal-memories" data-settings-panel' not in html


def test_application_settings_save_independently_by_backend_group() -> None:
    html = (ROOT / "orinoco" / "static" / "index.html").read_text(encoding="utf-8")
    script = (ROOT / "orinoco" / "static" / "app.js").read_text(encoding="utf-8")

    assert 'id="application-settings-save"' not in html
    assert 'id="application-settings-refresh"' in html
    assert 'save.dataset.saveSettingGroup = "true";' in script
    assert 'document.getElementById("application-settings-groups").addEventListener("click"' in script
    assert 'event.target.closest("[data-save-setting-group]")' in script
    assert "async function saveApplicationSettings(group)" in script
    assert 'body: JSON.stringify({ settings: values })' in script
    assert "if (value !== applicationSettingsOriginal.get(control.dataset.settingKey))" in script


def test_admin_settings_hub_uses_configuration_access_and_operations_categories() -> None:
    html = (ROOT / "orinoco" / "static" / "index.html").read_text(encoding="utf-8")

    for category in ("Configuration", "Integrations &amp; access", "Operations"):
        assert category in html
    for panel in ("admin-app-settings", "admin-identity-tools", "admin-persona-tools", "admin-discord-tools", "admin-tools", "admin-diagnostics"):
        assert f'data-settings-open="{panel}"' in html
        assert f'data-settings-panel="{panel}"' in html


def test_admin_dashboard_exposes_operational_alert_history_and_acknowledgement():
    html = (ROOT / "orinoco" / "static" / "index.html").read_text(encoding="utf-8")
    script = (ROOT / "orinoco" / "static" / "app.js").read_text(encoding="utf-8")
    styles = (ROOT / "orinoco" / "static" / "app.css").read_text(encoding="utf-8")

    assert 'id="admin-alert-summary"' in html
    assert 'id="admin-alert-list"' in html
    assert 'id="admin-alerts-refresh"' in html
    assert 'async function loadAdminAlerts()' in script
    assert '"/api/admin/alerts?active_only=false"' in script
    assert '"/api/admin/alerts/" + encodeURIComponent(alert.alert_key) + "/acknowledge"' in script
    assert 'admin-alert-acknowledge' in styles


def test_admin_integrations_have_separate_lazy_loaded_panels() -> None:
    html = (ROOT / "orinoco" / "static" / "index.html").read_text(encoding="utf-8")
    script = (ROOT / "orinoco" / "static" / "app.js").read_text(encoding="utf-8")

    for panel in ("admin-credentials", "admin-business-knowledge"):
        assert f'data-settings-panel="{panel}"' in html
        assert f'data-settings-open="{panel}"' in html
    assert 'if (panelId === "admin-credentials") await loadOperatorCredentialStatus();' in script
    assert 'if (panelId === "admin-business-knowledge") { await loadBusinessWebsiteStatus(); await loadWhmcsCatalogueStatus(); }' in script
    opener = script.split('settingsButton.addEventListener("click", () => {', 1)[1].split('});', 1)[0]
    assert "loadOperatorCredentialStatus" not in opener
    assert "loadBusinessWebsiteStatus" not in opener
    assert "loadWhmcsCatalogueStatus" not in opener


def test_settings_panel_returns_keyboard_focus_to_the_opening_hub_card() -> None:
    script = (ROOT / "orinoco" / "static" / "app.js").read_text(encoding="utf-8")

    assert "let settingsHubTrigger = null;" in script
    assert "settingsHubTrigger = button;" in script
    assert "const returnTarget = settingsHubTrigger && settingsHubTrigger.isConnected && !settingsHubTrigger.disabled" in script
    assert "settingsHubTrigger = null;" in script
    assert "returnTarget?.focus();" in script
    assert 'heading.focus({ preventScroll: true });' in script


def test_settings_dialog_clears_integration_secrets_on_close() -> None:
    script = (ROOT / "orinoco" / "static" / "app.js").read_text(encoding="utf-8")
    close_handler = script.split('settingsDialog.addEventListener("close", () => {', 1)[1].split('});', 1)[0]

    for secret_id in ("discord-bot-token", "credential-pterodactyl-application", "credential-whmcs-secret"):
        assert f'"{secret_id}"' in close_handler or f'getElementById("{secret_id}")' in close_handler


def test_admin_credentials_and_business_knowledge_are_separate_settings_panels() -> None:
    html = (ROOT / "orinoco" / "static" / "index.html").read_text(encoding="utf-8")

    for panel in ("admin-tools", "admin-credentials", "admin-business-knowledge"):
        assert f'id="{panel}" data-settings-panel="{panel}"' in html
    assert '</section>\n      <section class="settings-section" id="admin-credentials"' in html
    assert '</section>\n      <section class="settings-section" id="admin-business-knowledge"' in html


def test_admin_dashboard_shows_read_only_system_health_overview() -> None:
    html = (ROOT / "orinoco" / "static" / "index.html").read_text(encoding="utf-8")
    script = (ROOT / "orinoco" / "static" / "app.js").read_text(encoding="utf-8")

    assert 'id="admin-health-overall"' in html
    assert 'id="admin-health-components"' in html
    assert 'id="admin-health-refresh"' in html
    assert 'fetch("/api/admin/health"' in script
    assert "async function loadAdminHealth()" in script
    admin_view = script.split("function showAdminView()", 1)[1].split("function setDocumentFeedback", 1)[0]
    assert "loadAdminHealth();" in admin_view


def test_admin_module_readiness_summary_handles_unknown_and_empty_states() -> None:
    script = (ROOT / "orinoco" / "static" / "app.js").read_text(encoding="utf-8")

    assert 'Array.isArray(result.modules) ? result.modules : []' in script
    assert '["enabled", "disabled", "needs_configuration", "not_implemented"].includes(moduleInfo.state)' in script
    assert 'summary.textContent = `${counts.enabled || 0} ready' in script
    assert 'moduleInfo.control_plane || "Orinoco administrator settings"' in script
    assert 'moduleInfo.requires_restart' in script
    assert 'No optional feature status is currently available.' in script
    assert 'This is configuration readiness only, not a live worker-health check.' in script
