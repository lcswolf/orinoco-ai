"""Regression tests for the private Discord server manager."""

import ast
from pathlib import Path

SOURCE_PATH = Path("orinoco/discord/server_manager.py")


def _source():
    return SOURCE_PATH.read_text(encoding="utf-8")


def test_server_manager_registers_a_dm_only_private_command():
    source = _source()
    tree = ast.parse(source)
    command = next(
        node for node in ast.walk(tree)
        if isinstance(node, ast.AsyncFunctionDef) and node.name == "server"
    )
    decorators = [ast.unparse(item) for item in command.decorator_list]
    assert "app_commands.dm_only()" in decorators
    assert any("name='server'" in item or 'name="server"' in item for item in decorators)
    assert "ephemeral=True" in ast.get_source_segment(source, command)
    assert "discord_integration_enabled()" in ast.get_source_segment(source, command)
    assert 'get_runtime_setting("modules.hosting_support")' in ast.get_source_segment(source, command)


def test_server_selection_uses_authenticated_inventory_and_live_resources():
    source = _source()
    assert "list_accessible_servers(origin, token)" in source
    assert "get_server_resources(" in source
    assert "configured_panel_origin()" in source
    assert "decrypt_client_token(" in source
    assert "self.values[0]" in source
    assert "next(" in source
    assert "identifier" in source
    assert "interaction_check" in source
    assert "timeout=180" in source


def test_ask_orinoco_revalidates_link_and_never_executes_mutations():
    source = _source()
    assert "get_discord_panel_customer_user_id" in source
    assert "current_user != self.linked_user_id" in source
    assert "allow_auto_save_memories=False" in source
    assert "persist_exchange=False" in source
    assert "No server changes were made." in source
    assert "Never claim a change" in source
    assert "Do not invent access to files, console, plugins, backups, or server settings." in source
    assert "send_server_power_signal" not in source
    assert "subprocess" not in source
    assert "console" in source


def test_selected_customer_identity_is_kept_as_integer_for_chat_service():
    source = _source()
    assert "linked_user_id: int" in source
    assert "user_id=self.linked_user_id" in source
    assert "linked_user_id=current_user" in source
