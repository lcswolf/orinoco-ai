"""Quick-first, customer-scoped Minecraft Java and Bedrock status services."""
from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timezone

from orinoco.runtime_settings import get_runtime_setting
from orinoco.game_servers.contracts import GameServerAdapter, ServerReference
from orinoco.game_servers.investigation import game_server_status_check
from orinoco.game_servers.minecraft_adapter import MinecraftJavaAdapter
from orinoco.game_servers.minecraft_bedrock_adapter import MinecraftBedrockAdapter
from orinoco.game_servers.rust_adapter import RustA2SAdapter
from orinoco.game_servers.evidence import WorkloadAssessment
from orinoco.game_servers.workload_assessment import (
    assess_minecraft_bedrock_workload,
    assess_minecraft_java_workload,
    assess_rust_workload,
)
from orinoco.investigation.contracts import CheckContext, CheckResult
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
            raise TypeError("At least one trusted game-server status adapter is required.")
        checked: dict[str, GameServerAdapter] = {}
        for game, adapter in adapters.items():
            if game not in {"minecraft_java", "minecraft_bedrock", "rust"}:
                raise TypeError("Only reviewed Java, Bedrock and Rust adapters are supported.")
            spec = getattr(adapter, "spec", None)
            if spec is None or game not in spec.games or not spec.capabilities.status:
                raise TypeError("Each game-server adapter must declare matching read-only status capability.")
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

    async def assess_workload(
        self,
        *,
        authenticated_user_id: int,
        server_id: str,
        egg: object,
        game: str = "minecraft_java",
    ) -> WorkloadAssessment:
        """Assess Java, Bedrock or Rust using the same approved, bounded status path.

        The Egg must be a sanitised result from the authenticated customer's
        Pterodactyl Client API detail lookup. The adapter still rechecks current
        ownership and exact operator endpoint approval. If status checks are
        disabled or fail to produce a validated status, Egg-only evidence stays
        unknown rather than guessing.
        """
        if (
            not isinstance(authenticated_user_id, int)
            or isinstance(authenticated_user_id, bool)
            or authenticated_user_id < 1
        ):
            raise PermissionError("An authenticated Orinoco account is required.")
        if game not in {"minecraft_java", "minecraft_bedrock", "rust"}:
            raise ValueError("Unsupported game workload assessment.")
        server = ServerReference(customer_id=authenticated_user_id, server_id=server_id, game=game)
        adapter = self._adapters.get(game)
        assess = (assess_rust_workload if game == "rust" else assess_minecraft_bedrock_workload if game == "minecraft_bedrock" else assess_minecraft_java_workload)
        observed_at = datetime.now(timezone.utc)
        if not self._enabled or adapter is None:
            return assess(egg=egg, status=None, expected_server_id=server.server_id, observed_at=observed_at)
        context = CheckContext(
            tenant_id=str(authenticated_user_id),
            resource_id=server.server_id,
        )
        captured_status = []
        spec = game_server_status_check(
            adapter,
            server,
            cache_ttl_seconds=0.0,
            on_status=captured_status.append,
        )
        await self._coordinator.investigate(
            context,
            [spec],
            max_level=1,
        )
        status = captured_status[0] if captured_status else None
        return assess(egg=egg, status=status, expected_server_id=server.server_id, observed_at=observed_at)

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
        context = CheckContext(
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


def build_pterodactyl_game_server_status_service(
    *,
    database_path,
) -> MinecraftStatusService:
    """Build Java, Bedrock and Rust adapters over one approved endpoint resolver."""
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
            "rust": RustA2SAdapter(endpoint_resolver=resolver),
        }
    )


# Backwards-compatible name retained for existing Minecraft callers.
build_pterodactyl_minecraft_status_service = build_pterodactyl_game_server_status_service
