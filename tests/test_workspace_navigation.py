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


def test_admin_settings_hub_uses_clear_categories_and_separate_destinations() -> None:
    html = (ROOT / "orinoco" / "static" / "index.html").read_text(encoding="utf-8")
    script = (ROOT / "orinoco" / "static" / "app.js").read_text(encoding="utf-8")

    for category in ("Configuration", "Integrations &amp; access", "Operations"):
        assert category in html
    for panel in ("admin-credentials", "admin-business-knowledge", "admin-diagnostics"):
        assert f'data-settings-panel="{panel}"' in html
        assert f'data-settings-open="{panel}"' in html
    assert "if (panelId.startsWith(\"admin-\") && currentUser.role !== \"admin\") return;" in script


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

def test_settings_panel_returns_keyboard_focus_to_the_opening_hub_card() -> None:
    script = (ROOT / "orinoco" / "static" / "app.js").read_text(encoding="utf-8")

    assert "let settingsHubTrigger = null;" in script
    assert "settingsHubTrigger = button;" in script
    assert "const returnTarget = settingsHubTrigger && settingsHubTrigger.isConnected && !settingsHubTrigger.disabled" in script
    assert "settingsHubTrigger = null;" in script
    assert "returnTarget?.focus();" in script




def test_settings_dialog_clears_pterodactyl_application_api_key_on_close() -> None:
    script = (ROOT / "orinoco" / "static" / "app.js").read_text(encoding="utf-8")

    close_handler = script.split('settingsDialog.addEventListener("close", () => {', 1)[1].split('});', 1)[0]
    assert '"credential-pterodactyl-application"' in close_handler



def test_admin_credentials_panel_closes_before_business_knowledge_panel() -> None:
    html = (ROOT / "orinoco" / "static" / "index.html").read_text(encoding="utf-8")

    assert '</div>\n      </section>\n      <section class="settings-section" id="admin-business-knowledge"' in html
    assert '</div>\n      </section>\n      </section>\n      <section class="settings-section" id="admin-business-knowledge"' not in html


def test_admin_dashboard_shortcut_clears_stale_settings_hub_focus_target() -> None:
    script = (ROOT / "orinoco" / "static" / "app.js").read_text(encoding="utf-8")
    handler = script.split('document.querySelectorAll("[data-admin-section]")', 1)[1].split('});', 1)[0]

    assert "settingsHubTrigger = null;" in handler
    assert handler.index("settingsHubTrigger = null;") < handler.index("showSettingsPanel(panelId);")


def test_settings_dialog_clears_discord_bot_token_on_close() -> None:
    script = (ROOT / "orinoco" / "static" / "app.js").read_text(encoding="utf-8")
    close_handler = script.split('settingsDialog.addEventListener("close", () => {', 1)[1].split('});', 1)[0]

    assert 'document.getElementById("discord-bot-token").value = "";' in close_handler
