"""Public Discord command help generated from the registered command tree."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any


def format_public_command_help(commands: Iterable[Any], *, language: str = "en") -> str:
    """Render registered customer-facing commands without exposing staff-only entries."""
    public_commands = [
        command for command in commands
        if getattr(command, "extras", {}).get("public_help", True) is not False
    ]
    public_commands.sort(key=lambda command: str(getattr(command, "qualified_name", command.name)).casefold())
    if language == "cy":
        lines = ["**Gorchmynion cyhoeddus Orinoco**", "Dyma'r gorchmynion sydd ar gael i gwsmeriaid:"]
        empty = "Nid oes gorchmynion cyhoeddus ar gael ar hyn o bryd."
        footer = "Defnyddiwch /help unrhyw bryd i weld y rhestr ddiweddaraf."
    else:
        lines = ["**Orinoco public commands**", "Here are the customer commands available in this Discord:"]
        empty = "There are no public commands available right now."
        footer = "Use /help any time to see the latest command list."
    for command in public_commands:
        name = str(getattr(command, "qualified_name", command.name))
        description = str(getattr(command, "description", "") or "").strip()
        lines.append(f"• **/{name}** — {description or ('Gorchymyn Orinoco' if language == 'cy' else 'Orinoco command')}")
    if not public_commands:
        lines.append(empty)
    lines.extend(["", footer])
    return "\\n".join(lines)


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
