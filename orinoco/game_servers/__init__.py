"""Shared contracts for optional game-server connectivity adapters."""

from orinoco.game_servers.contracts import (
    AdapterCapabilities,
    GameServerAdapter,
    ServerReference,
    ServerStatus,
)
from orinoco.game_servers.registry import AdapterRegistry, AdapterSpec

__all__ = [
    "AdapterCapabilities",
    "AdapterRegistry",
    "AdapterSpec",
    "GameServerAdapter",
    "ServerReference",
    "ServerStatus",
]
