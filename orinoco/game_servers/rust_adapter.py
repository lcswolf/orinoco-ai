from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import datetime, timezone

from orinoco.game_servers.contracts import AdapterCapabilities, ServerReference, ServerStatus
from orinoco.game_servers.minecraft_java import ApprovedGameEndpoint
from orinoco.game_servers.registry import AdapterSpec
from orinoco.game_servers.rust_a2s import RustA2SInfoClient

EndpointResolver = Callable[[ServerReference], Awaitable[ApprovedGameEndpoint]]
RUST_GAME_ID = 252490


class RustA2SAdapter:
    """Read-only Rust adapter requiring trusted allocation approval and Rust GameID."""

    def __init__(self, *, endpoint_resolver: EndpointResolver, client: RustA2SInfoClient | None = None) -> None:
        if not callable(endpoint_resolver):
            raise TypeError("A trusted endpoint resolver is required.")
        self._resolve_endpoint = endpoint_resolver
        self._client = client or RustA2SInfoClient()

    @property
    def spec(self) -> AdapterSpec:
        return AdapterSpec(
            adapter_id="rust_a2s_status",
            display_name="Rust A2S status",
            games=("rust",),
            protocols=("valve-a2s-info",),
            capabilities=AdapterCapabilities(status=True),
            optional=True,
            enabled_by_default=False,
        )

    async def get_status(self, server: ServerReference) -> ServerStatus:
        if not isinstance(server, ServerReference):
            raise TypeError("A validated server reference is required.")
        if server.game != "rust":
            raise ValueError("This adapter supports Rust only.")

        endpoint = await self._resolve_endpoint(server)
        if not isinstance(endpoint, ApprovedGameEndpoint):
            raise PermissionError("The server has no approved Rust status endpoint.")
        if (
            endpoint.tenant_id != str(server.customer_id)
            or endpoint.resource_id != server.server_id
            or not endpoint.approval_id
            or endpoint.protocol != "valve-a2s-info"
            or endpoint.transport != "udp"
        ):
            raise PermissionError("The approved endpoint does not match this Rust server and protocol.")

        result = await self._client.query(endpoint)
        if not isinstance(result.game_id, int) or isinstance(result.game_id, bool) or result.game_id != RUST_GAME_ID:
            raise ValueError("The approved endpoint did not identify as a Rust server.")

        return ServerStatus(
            adapter_id=self.spec.adapter_id,
            server_id=server.server_id,
            state="online",
            checked_at=datetime.now(timezone.utc),
            players_online=result.players_online,
            players_max=result.players_max,
            details={"game_id": result.game_id},
        )
