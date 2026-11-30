"""Shared contracts for optional game-server connectivity adapters."""

from orinoco.game_servers.contracts import (
    AdapterCapabilities,
    GameServerAdapter,
    ServerReference,
    ServerStatus,
)
from orinoco.game_servers.registry import AdapterRegistry, AdapterSpec
from orinoco.game_servers.investigation import game_server_status_check

__all__ = [
    "AdapterCapabilities",
    "AdapterRegistry",
    "AdapterSpec",
    "GameServerAdapter",
    "game_server_status_check",
    "ServerReference",
    "ServerStatus",
]
