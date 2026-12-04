"""Quick-first, customer-scoped Minecraft Java and Bedrock status services."""
from __future__ import annotations

from collections.abc import Mapping

from orinoco.runtime_settings import get_runtime_setting
from orinoco.game_servers.contracts import GameServerAdapter, ServerReference
from orinoco.game_servers.investigation import game_server_status_check
from orinoco.game_servers.minecraft_adapter import MinecraftJavaAdapter
from orinoco.game_servers.minecraft_bedrock_adapter import MinecraftBedrockAdapter
from orinoco.investigation.contracts import CheckResult
from orinoco.investigation.coordinator import InvestigationCoordinator


class MinecraftStatusService:
    """Run one tenant-scoped Level 1 status check through an approved adapter."""

    def __init__(
        self,
        *,
        adapters: Mapping[str, GameServerAdapter],
        coordinator: InvestigationCoordinator | None = None,
        enabled: bool | None = None,
    ) -> None:
        if not isinstance(adapters, Mapping) or not adapters:
            raise TypeError("At least one trusted Minecraft status adapter is required.")
        checked: dict[str, GameServerAdapter] = {}
        for game, adapter in adapters.items():
            if game not in {"minecraft_java", "minecraft_bedrock"}:
                raise TypeError("Only reviewed Minecraft Java and Bedrock adapters are supported.")
            spec = getattr(adapter, "spec", None)
            if spec is None or game not in spec.games or not spec.capabilities.status:
                raise TypeError("Each Minecraft adapter must declare matching read-only status capability.")
            checked[game] = adapter
        self._adapters = checked
        self._enabled = (
            bool(get_runtime_setting("modules.game_server_status"))
            if enabled is None else enabled
        )
        if not isinstance(self._enabled, bool):
            raise TypeError("The game-server status feature flag must be boolean.")
        self._coordinator = coordinator or InvestigationCoordinator(
            timeout_seconds=4.0,
            max_concurrent_checks=4,
            max_queued_investigations=16,
            max_cache_entries=512,
        )

    async def check(
        self,
        *,
        authenticated_user_id: int,
        server_id: str,
        game: str = "minecraft_java",
    ) -> CheckResult:
        """Check a server selected by an authenticated caller, never a model endpoint."""
        if not self._enabled:
            return CheckResult(status="unsupported")
        if (
            not isinstance(authenticated_user_id, int)
            or isinstance(authenticated_user_id, bool)
            or authenticated_user_id < 1
        ):
            raise PermissionError("An authenticated Orinoco account is required.")
        adapter = self._adapters.get(game) if isinstance(game, str) else None
        if adapter is None:
            return CheckResult(status="unsupported")
        server = ServerReference(
            customer_id=authenticated_user_id,
            server_id=server_id,
            game=game,
        )
        context = __import__(
            "orinoco.investigation.contracts",
            fromlist=["CheckContext"],
        ).CheckContext(
            tenant_id=str(authenticated_user_id),
            resource_id=server.server_id,
        )
        spec = game_server_status_check(
            adapter,
            server,
            cache_ttl_seconds=0.0,
        )
        report = await self._coordinator.investigate(
            context,
            [spec],
            max_level=1,
        )
        return report.final_result


class MinecraftJavaStatusService(MinecraftStatusService):
    """Compatibility wrapper for callers that intentionally request Java only."""

    def __init__(
        self,
        *,
        adapter: MinecraftJavaAdapter,
        coordinator: InvestigationCoordinator | None = None,
        enabled: bool | None = None,
    ) -> None:
        if not isinstance(adapter, MinecraftJavaAdapter):
            raise TypeError("A trusted Minecraft Java adapter is required.")
        super().__init__(
            adapters={"minecraft_java": adapter},
            coordinator=coordinator,
            enabled=enabled,
        )


def build_pterodactyl_minecraft_status_service(
    *,
    database_path,
) -> MinecraftStatusService:
    """Build Java TCP and Bedrock UDP adapters over one approved endpoint resolver."""
    from orinoco.hosting.minecraft_resolver import (
        build_pterodactyl_minecraft_endpoint_resolver,
    )

    resolver = build_pterodactyl_minecraft_endpoint_resolver(
        database_path=database_path
    )
    return MinecraftStatusService(
        adapters={
            "minecraft_java": MinecraftJavaAdapter(endpoint_resolver=resolver),
            "minecraft_bedrock": MinecraftBedrockAdapter(endpoint_resolver=resolver),
        }
    )
