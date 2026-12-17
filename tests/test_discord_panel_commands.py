"""Regression tests for Discord-native Pterodactyl account commands and privacy."""

import ast
from pathlib import Path

WORKER_PATH = Path("orinoco/discord/worker.py")
APP_PATH = Path("orinoco/static/app.js")
HTML_PATH = Path("orinoco/static/index.html")


def _discord_commands():
    tree = ast.parse(WORKER_PATH.read_text(encoding="utf-8"))
    client = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "OrinocoDiscordClient")
    register = next(node for node in client.body if isinstance(node, ast.FunctionDef) and node.name == "_register_commands")
    commands = {}
    for node in ast.walk(register):
        if not isinstance(node, ast.AsyncFunctionDef):
            continue
        for decorator in node.decorator_list:
            if not isinstance(decorator, ast.Call) or not isinstance(decorator.func, ast.Attribute):
                continue
            if decorator.func.attr != "command":
                continue
            name = next(
                (keyword.value.value for keyword in decorator.keywords
                 if keyword.arg == "name" and isinstance(keyword.value, ast.Constant)),
                None,
            )
            if name:
                commands[name] = node
    return commands


def _source_segment(source, node):
    return ast.get_source_segment(source, node) or ""


def test_customer_panel_commands_are_dm_only_and_reply_ephemerally():
    commands = _discord_commands()
    expected = {"link", "accounts", "select_account", "servers", "unlink", "approve_action", "reject_action", "status"}
    assert expected <= commands.keys()
    worker_source = WORKER_PATH.read_text(encoding="utf-8")
    for name in expected:
        command = commands[name]
        assert "app_commands.dm_only()" in [ast.unparse(item) for item in command.decorator_list], name
        assert "ephemeral=True" in _source_segment(worker_source, command), name


def test_link_command_collects_credentials_only_in_modal_not_slash_arguments():
    commands = _discord_commands()
    link = commands["link"]
    assert [arg.arg for arg in link.args.args + link.args.kwonlyargs] == ["interaction"]
    source = WORKER_PATH.read_text(encoding="utf-8")
    assert 'title="Link Cymru Hosting Game Panel account"' in source
    assert 'label="Game Panel username"' in source
    assert 'label="Your Cymru Hosting Game Panel Client API key"' in source
    assert "await modal_interaction.response.defer(ephemeral=True, thinking=True)" in source
    assert "await modal_interaction.followup.send(" in source
    assert 'finally:\n                        token = ""' in source


def test_account_commands_keep_selection_and_unlink_explicit():
    worker_source = WORKER_PATH.read_text(encoding="utf-8")
    commands = _discord_commands()
    select_source = _source_segment(worker_source, commands["select_account"])
    unlink_source = _source_segment(worker_source, commands["unlink"])
    assert "activate_discord_panel_account" in select_source
    assert "Pending server confirmations have been invalidated" in select_source
    assert "username: str | None = None" in unlink_source
    assert "multiple accounts" in unlink_source.lower()
    assert "unlink_discord_panel_account" in unlink_source


def test_retired_web_linking_controls_and_handlers_are_removed():
    app = APP_PATH.read_text(encoding="utf-8")
    html = HTML_PATH.read_text(encoding="utf-8")
    retired_markers = (
        "hosting-connect-form", "hosting-client-api-key", "hosting-connect-submit",
        "hosting-disconnect", "discord-link-generate", "discord-link-code",
        "/api/discord/link-code", "/api/discord/unlink", "/api/hosting/connect",
    )
    for marker in retired_markers:
        assert marker not in app, marker
        assert marker not in html, marker
    assert "Customer linking is handled privately in Discord" in app
    assert "Cymru Hosting Game Panel accounts are linked privately in Discord" in app


def test_server_share_cancel_callback_receives_interaction_before_button():
    tree = ast.parse(WORKER_PATH.read_text(encoding="utf-8"))
    cancel = next(
        node for node in ast.walk(tree)
        if isinstance(node, ast.AsyncFunctionDef)
        and node.name == "cancel"
        and any(argument.arg == "cancel_interaction" for argument in node.args.args)
    )
    assert [argument.arg for argument in cancel.args.args] == [
        "self", "cancel_interaction", "button"
    ]
    assert ast.unparse(cancel.args.args[1].annotation) == "discord.Interaction"
    assert ast.unparse(cancel.args.args[2].annotation) == "discord.ui.Button"


def test_public_server_sharing_requires_owner_confirmation_and_minimises_data():
    commands = _discord_commands()
    assert "share_servers" in commands
    worker_source = WORKER_PATH.read_text(encoding="utf-8")
    command_source = _source_segment(worker_source, commands["share_servers"])
    assert "app_commands.guild_only()" in [ast.unparse(item) for item in commands["share_servers"].decorator_list]
    assert "ephemeral=True" in command_source
    assert "Publish server names here" in command_source
    assert "confirm_interaction.user.id != self.owner_id" in command_source
    assert "get_discord_panel_customer_user_id" in command_source
    assert "self.panel_account_id" in command_source
    assert "list_accessible_servers(latest_origin, latest_token)" in command_source
    assert "allowed_mentions=discord.AllowedMentions.none()" in command_source
    assert "Resource usage, identifiers" in command_source
    assert "account details and credentials" in command_source
    assert "are never included" in command_source
    assert "Server sharing cancelled. Nothing was published." in command_source


def test_power_action_approval_view_disables_buttons_without_unsupported_view_method():
    tree = ast.parse(WORKER_PATH.read_text(encoding="utf-8"))
    view = next(
        node for node in ast.walk(tree)
        if isinstance(node, ast.ClassDef) and node.name == "PowerActionApprovalView"
    )
    methods = {
        node.name: node for node in view.body
        if isinstance(node, ast.AsyncFunctionDef)
    }
    assert {"_finish", "on_timeout"} <= methods.keys()
    for name in ("_finish", "on_timeout"):
        source = _source_segment(WORKER_PATH.read_text(encoding="utf-8"), methods[name])
        assert "for item in self.children" in source, name
        assert "item.disabled = True" in source, name
        assert "disable_all_items" not in source, name
