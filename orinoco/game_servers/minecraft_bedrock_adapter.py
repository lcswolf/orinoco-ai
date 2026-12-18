"""Provider-scoped Minecraft Bedrock status adapter."""
from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import datetime, timezone

from orinoco.game_servers.contracts import AdapterCapabilities, ServerReference, ServerStatus
from orinoco.game_servers.minecraft_bedrock import MinecraftBedrockStatusClient
from orinoco.game_servers.minecraft_java import ApprovedGameEndpoint
from orinoco.game_servers.registry import AdapterSpec
from orinoco.game_servers.version_evidence import extract_reported_game_version

EndpointResolver = Callable[[ServerReference], Awaitable[ApprovedGameEndpoint]]


class MinecraftBedrockAdapter:
    """Read-only Bedrock adapter; all endpoints come from a trusted resolver."""

    def __init__(
        self,
        *,
        endpoint_resolver: EndpointResolver,
        client: MinecraftBedrockStatusClient | None = None,
    ) -> None:
        if not callable(endpoint_resolver):
            raise TypeError("A trusted endpoint resolver is required.")
        self._resolve_endpoint = endpoint_resolver
        self._client = client or MinecraftBedrockStatusClient()

    @property
    def spec(self) -> AdapterSpec:
        return AdapterSpec(
            adapter_id="minecraft_bedrock_status",
            display_name="Minecraft Bedrock status",
            games=("minecraft_bedrock",),
            protocols=("raknet-unconnected-ping",),
            capabilities=AdapterCapabilities(status=True),
            optional=True,
            enabled_by_default=False,
        )

    async def get_status(self, server: ServerReference) -> ServerStatus:
        if not isinstance(server, ServerReference):
            raise TypeError("A validated server reference is required.")
        if server.game != "minecraft_bedrock":
            raise ValueError("This adapter supports Minecraft Bedrock only.")
        endpoint = await self._resolve_endpoint(server)
        if not isinstance(endpoint, ApprovedGameEndpoint):
            raise PermissionError("The server has no approved status endpoint.")
        if (
            endpoint.tenant_id != str(server.customer_id)
            or endpoint.resource_id != server.server_id
            or not endpoint.approval_id
        ):
            raise PermissionError("The approved endpoint does not match this server.")
        status = await self._client.query(endpoint)
        return ServerStatus(
            adapter_id=self.spec.adapter_id,
            server_id=server.server_id,
            state="online",
            checked_at=datetime.now(timezone.utc),
            players_online=status.players_online,
            players_max=status.players_max,
            version=extract_reported_game_version(status.version),
        )
