"""Read-only Minecraft Java adapter with an injected trusted endpoint resolver.

The resolver is the security boundary between a customer-owned Pterodactyl
server reference and an operator-approved network destination. This module
never derives hosts or ports from chat/model input.
"""
from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import datetime, timezone

from orinoco.game_servers.contracts import (
    AdapterCapabilities,
    ServerReference,
    ServerStatus,
)
from orinoco.game_servers.minecraft_java import (
    ApprovedGameEndpoint,
    MinecraftJavaStatusClient,
)
from orinoco.game_servers.registry import AdapterSpec
from orinoco.game_servers.version_evidence import extract_reported_game_version

EndpointResolver = Callable[[ServerReference], Awaitable[ApprovedGameEndpoint]]


class MinecraftJavaAdapter:
    """A single-game read-only adapter; endpoint resolution is injected."""

    def __init__(
        self,
        *,
        endpoint_resolver: EndpointResolver,
        client: MinecraftJavaStatusClient | None = None,
    ) -> None:
        if not callable(endpoint_resolver):
            raise TypeError("A trusted endpoint resolver is required.")
        self._resolve_endpoint = endpoint_resolver
        self._client = client or MinecraftJavaStatusClient()

    @property
    def spec(self) -> AdapterSpec:
        return AdapterSpec(
            adapter_id="minecraft_java_status",
            display_name="Minecraft Java status",
            games=("minecraft_java",),
            protocols=("minecraft-java-status",),
            capabilities=AdapterCapabilities(status=True),
            optional=True,
            enabled_by_default=False,
        )

    async def get_status(self, server: ServerReference) -> ServerStatus:
        """Recheck resolver scope and query only its explicitly approved target."""
        if not isinstance(server, ServerReference):
            raise TypeError("A validated server reference is required.")
        if server.game != "minecraft_java":
            raise ValueError("This adapter supports Minecraft Java only.")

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
