"""Public Discord command help generated from the registered command tree."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any


def format_public_command_help(commands: Iterable[Any], *, language: str = "en") -> str:
    """Render registered customer-facing commands without exposing staff-only entries."""
    public_names = {
        "help", "link", "accounts", "select_account", "servers", "share_servers",
        "unlink", "approve_action", "reject_action", "status", "server",
    }
    public_commands = [
        command for command in commands
        if str(getattr(command, "qualified_name", command.name)) in public_names
        and (getattr(command, "extras", None) or {}).get("public_help", True) is not False
    ]
    public_commands.sort(key=lambda command: str(getattr(command, "qualified_name", command.name)).casefold())
    categories = {
        "Account": {"link", "accounts", "select_account", "unlink", "status"},
        "Servers": {"servers", "server", "share_servers"},
        "Server actions": {"approve_action", "reject_action"},
    }
    labels = {"Account": "Cyfrif", "Servers": "Gweinyddwyr", "Server actions": "Camau gweinydd"} if language == "cy" else {}
    welsh_descriptions = {
        "help": "Dangos gorchmynion cyhoeddus Orinoco",
        "link": "Cysylltu cyfrif Game Panel a hunaniaeth Discord",
        "accounts": "Rhestru cyfrifon Game Panel cysylltiedig",
        "select_account": "Dewis cyfrif Game Panel gweithredol",
        "servers": "Rhestru gweinyddion sydd ar gael i gyfrif gweithredol",
        "server": "Agor rheolwr gweinydd preifat",
        "share_servers": "Rhagolwg a dewis rhannu enwau gweinyddion",
        "unlink": "Datgysylltu cyfrif Game Panel",
        "approve_action": "Cadarnhau cais gweithredu gweinydd arfaethedig",
        "reject_action": "Canslo cais gweithredu gweinydd",
        "status": "Gwirio cysylltiadau cyfrif Game Panel",
    }
    examples = {
        "link": "/link", "accounts": "/accounts",
        "select_account": "/select_account username:<username-from-accounts>",
        "servers": "/servers", "server": "/server", "share_servers": "/share_servers",
        "unlink": "/unlink username:<username>",
        "approve_action": "/approve_action approval_id:<confirmation-reference>",
        "reject_action": "/reject_action approval_id:<confirmation-reference>",
        "status": "/status", "help": "/help",
    }
    if language == "cy":
        lines = ["**Gorchmynion cyhoeddus Orinoco**", "Dyma'r gorchmynion sydd ar gael i gwsmeriaid:"]
        empty = "Nid oes gorchmynion cyhoeddus ar gael ar hyn o bryd."
        footer = "Defnyddiwch /help unrhyw bryd i weld y rhestr ddiweddaraf."
        example_label, other_label = "Enghraifft", "Eraill"
    else:
        lines = ["**Orinoco public commands**", "Here are the customer commands available in this Discord:"]
        empty = "There are no public commands available right now."
        footer = "Use /help any time to see the latest command list."
        example_label, other_label = "Example", "Other"
    grouped: dict[str, list[Any]] = {}
    for command in public_commands:
        name = str(getattr(command, "qualified_name", command.name))
        category = next((key for key, names in categories.items() if name in names), "Other")
        grouped.setdefault(category, []).append(command)
    for category in ("Account", "Servers", "Server actions", "Other"):
        entries = grouped.get(category, [])
        if not entries:
            continue
        lines.append(chr(10) + "**" + labels.get(category, category if category != "Other" else other_label) + "**")
        for command in entries:
            name = str(getattr(command, "qualified_name", command.name))
            description = str(getattr(command, "description", "") or "").strip()
            detail = (welsh_descriptions.get(name, "Gorchymyn Orinoco") if language == "cy" else description or "Orinoco command")
            lines.append("• **/" + name + "** — " + detail)
            if name in examples:
                lines.append("  _" + example_label + ":_ `" + examples[name] + "`")
    if not public_commands:
        lines.append(empty)
    lines.extend(["", footer])
    return chr(10).join(lines)


def register_public_help_command(client: Any) -> None:
    """Register /help after all public command modules have registered their commands."""
    tree = client.tree

    @tree.command(name="help", description="Show public Orinoco commands and what they do")
    async def help_command(interaction: Any) -> None:
        from orinoco.chat.context import detect_message_language

        locale = str(getattr(interaction, "locale", "") or "").casefold()
        language = "cy" if locale.startswith("cy") else detect_message_language(locale)
        response = format_public_command_help(tree.get_commands(), language=language)
        await interaction.response.send_message(response, ephemeral=True)
