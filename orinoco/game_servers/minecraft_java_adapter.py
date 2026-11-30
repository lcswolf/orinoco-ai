"""Customer-scoped Minecraft Java Server List Ping adapter."""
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
    GameQueryRateLimited,
    GameQueryTimeout,
    GameQueryUnavailable,
    MinecraftJavaStatusClient,
)
from orinoco.game_servers.registry import AdapterSpec


EndpointResolver = Callable[[ServerReference], Awaitable[ApprovedGameEndpoint]]


class MinecraftJavaQueryAdapter:
    """Optional read-only Java status adapter backed by a trusted endpoint resolver.

    The resolver must verify customer ownership and operator approval on every
    call. The adapter checks the returned scope again before network activity.
    It is deliberately not registered or enabled automatically.
    """

    spec = AdapterSpec(
        adapter_id="minecraft_java_status",
        display_name="Minecraft Java status query",
        games=("minecraft_java",),
        protocols=("minecraft-java-server-list-ping",),
        capabilities=AdapterCapabilities(status=True),
        optional=True,
        enabled_by_default=False,
    )

    def __init__(
        self,
        endpoint_resolver: EndpointResolver,
        *,
        client: MinecraftJavaStatusClient | None = None,
    ) -> None:
        self._endpoint_resolver = endpoint_resolver
        self._client = client or MinecraftJavaStatusClient()

    async def get_status(self, server: ServerReference) -> ServerStatus:
        if server.game != "minecraft_java":
            raise ValueError("This adapter only supports Minecraft Java servers.")

        try:
            endpoint = await self._endpoint_resolver(server)
        except PermissionError:
            return ServerStatus(
                self.spec.adapter_id,
                server.server_id,
                "permission_denied",
                datetime.now(timezone.utc),
            )
        if not isinstance(endpoint, ApprovedGameEndpoint):
            return ServerStatus(
                self.spec.adapter_id,
                server.server_id,
                "permission_denied",
                datetime.now(timezone.utc),
            )
        if endpoint.tenant_id != str(server.customer_id) or endpoint.resource_id != server.server_id:
            return ServerStatus(
                self.spec.adapter_id,
                server.server_id,
                "permission_denied",
                datetime.now(timezone.utc),
            )

        try:
            result = await self._client.query(endpoint)
        except GameQueryRateLimited:
            return ServerStatus(
                self.spec.adapter_id,
                server.server_id,
                "rate_limited",
                datetime.now(timezone.utc),
            )
        except GameQueryTimeout:
            return ServerStatus(
                self.spec.adapter_id,
                server.server_id,
                "timed_out",
                datetime.now(timezone.utc),
            )
        except GameQueryUnavailable:
            return ServerStatus(
                self.spec.adapter_id,
                server.server_id,
                "unreachable",
                datetime.now(timezone.utc),
            )

        # A valid status response means the query protocol is responding. Do
        # not pass through version strings, MOTD, player samples or other text.
        return ServerStatus(
            adapter_id=self.spec.adapter_id,
            server_id=server.server_id,
            state="online",
            checked_at=datetime.now(timezone.utc),
            players_online=result.players_online,
            players_max=result.players_max,
        )
