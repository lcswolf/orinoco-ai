"""Fixed, read-only command catalog for supported Source RCON games.

Never accept a command string from a user, model, Discord message or provider
response. Callers select a named operation from this catalog only.
"""
from __future__ import annotations

from types import MappingProxyType

_COMMANDS = {
    "minecraft_java": MappingProxyType({
        "players": "list",
        "version": "version",
    }),
    "rust": MappingProxyType({
        "players": "playerlist",
        "player_count": "players",
    }),
}


class RconCommandNotAllowed(ValueError):
    """Raised when a requested operation is not in the read-only catalog."""


def supported_games() -> tuple[str, ...]:
    return tuple(_COMMANDS)


def allowed_operations(game: str) -> tuple[str, ...]:
    commands = _COMMANDS.get(game)
    if commands is None:
        raise RconCommandNotAllowed("That RCON game adapter is not supported.")
    return tuple(commands)


def command_for(game: str, operation: str) -> str:
    """Resolve a symbolic operation to a fixed command; never pass through input."""
    commands = _COMMANDS.get(game)
    if commands is None or operation not in commands:
        raise RconCommandNotAllowed("That RCON operation is not available.")
    return commands[operation]
