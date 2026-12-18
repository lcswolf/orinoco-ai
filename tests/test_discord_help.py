"""Tests for the generated public Discord help command."""

from types import SimpleNamespace

from orinoco.discord.help import format_public_command_help


def command(name, description, *, public=True):
    return SimpleNamespace(
        name=name,
        qualified_name=name,
        description=description,
        extras={"public_help": public},
    )


def test_help_lists_public_commands_in_stable_order_with_descriptions():
    result = format_public_command_help([
        command("server", "Open your private server manager"),
        command("link", "Link your Game Panel account"),
    ])
    assert result.index("/link") < result.index("/server")
    assert "Link your Game Panel account" in result
    assert "Open your private server manager" in result
    assert "/help" in result


def test_help_never_lists_commands_marked_staff_only():
    result = format_public_command_help([
        command("help", "Show public commands"),
        command("staff-audit", "Review staff activity", public=False),
    ])
    assert "/help" in result
    assert "staff-audit" not in result
    assert "Review staff activity" not in result


def test_help_has_welsh_and_empty_catalogue_fallbacks():
    welsh = format_public_command_help([command("link", "Cysylltu cyfrif")], language="cy")
    empty = format_public_command_help([])
    assert "Gorchmynion cyhoeddus Orinoco" in welsh
    assert "Cysylltu cyfrif" in welsh
    assert "no public commands" in empty



def test_help_groups_commands_and_includes_safe_usage_examples():
    result = format_public_command_help([command("server", "Open your private server manager"), command("link", "Link your Game Panel account"), command("select_account", "Choose your active account"), command("share_servers", "Choose whether to share server names"), command("approve_action", "Confirm a pending server action")])
    assert "**Account**" in result
    assert "**Servers**" in result
    assert "**Server actions**" in result
    assert "/select_account username:<username-from-accounts>" in result
    assert "/approve_action approval_id:<confirmation-reference>" in result
    assert "/share_servers" in result


def test_welsh_help_includes_welsh_category_labels_and_examples():
    result = format_public_command_help([command("server", "Agor rheolwr eich gweinydd preifat"), command("link", "Cysylltu cyfrif Game Panel")], language="cy")
    assert "**Cyfrif**" in result
    assert "**Gweinyddwyr**" in result
    assert "Enghraifft:" in result
    assert "Agor rheolwr gweinydd preifat" in result
    assert "Open your private server manager" not in result



def test_help_hides_unknown_commands_by_default():
    result = format_public_command_help([command("future-admin", "Privileged administration"), command("link", "Link account")])
    assert "/future-admin" not in result
    assert "Privileged administration" not in result
    assert "/link" in result
