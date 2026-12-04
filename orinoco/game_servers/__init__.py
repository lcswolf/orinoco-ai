"""Shared contracts for optional game-server connectivity adapters."""

from orinoco.game_servers.contracts import (
    AdapterCapabilities,
    GameServerAdapter,
    ServerReference,
    ServerStatus,
)
from orinoco.game_servers.registry import AdapterRegistry, AdapterSpec
from orinoco.game_servers.investigation import game_server_status_check
from orinoco.game_servers.minecraft_adapter import MinecraftJavaAdapter
from orinoco.game_servers.minecraft_bedrock_adapter import MinecraftBedrockAdapter

__all__ = [
    "AdapterCapabilities",
    "AdapterRegistry",
    "AdapterSpec",
    "GameServerAdapter",
    "MinecraftJavaAdapter",
    "MinecraftBedrockAdapter",
    "game_server_status_check",
    "ServerReference",
    "ServerStatus",
]
