"""Shared contracts for optional game-server connectivity adapters."""

from orinoco.game_servers.contracts import (
    AdapterCapabilities,
    GameServerAdapter,
    ServerReference,
    ServerStatus,
)
from orinoco.game_servers.registry import AdapterRegistry, AdapterSpec
from orinoco.game_servers.minecraft_java import ApprovedGameEndpoint, MinecraftJavaStatusClient
from orinoco.game_servers.minecraft_java_adapter import MinecraftJavaQueryAdapter
from orinoco.game_servers.investigation import game_server_status_check

__all__ = [
    "AdapterCapabilities",
    "ApprovedGameEndpoint",
    "AdapterRegistry",
    "AdapterSpec",
    "GameServerAdapter",
    "MinecraftJavaQueryAdapter",
    "MinecraftJavaStatusClient",
    "game_server_status_check",
    "ServerReference",
    "ServerStatus",
]
