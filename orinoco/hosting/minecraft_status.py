"""Quick-first Minecraft Java status service for trusted application callers."""
from __future__ import annotations

import os

from orinoco.runtime_settings import get_runtime_setting

from orinoco.game_servers.contracts import ServerReference
from orinoco.game_servers.investigation import game_server_status_check
from orinoco.game_servers.minecraft_adapter import MinecraftJavaAdapter
from orinoco.game_servers.minecraft_bedrock_adapter import MinecraftBedrockAdapter
from orinoco.investigation.contracts import CheckContext, CheckResult
from orinoco.investigation.coordinator import InvestigationCoordinator


class MinecraftJavaStatusService:
    """Run one tenant-scoped Level 1 status check with a bounded shared queue."""

    def __init__(
        self,
        *,
        adapter: MinecraftJavaAdapter,
        coordinator: InvestigationCoordinator | None = None,
        enabled: bool | None = None,
    ) -> None:
        if not isinstance(adapter, MinecraftJavaAdapter):
            raise TypeError("A trusted Minecraft Java adapter is required.")
        self._adapter = adapter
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

    async def check(self, *, authenticated_user_id: int, server_id: str) -> CheckResult:
        """Check a server selected by an authenticated caller, never a model endpoint."""
        if not self._enabled:
            return CheckResult(status="unsupported")
        if (
            not isinstance(authenticated_user_id, int)
            or isinstance(authenticated_user_id, bool)
            or authenticated_user_id < 1
        ):
            raise PermissionError("An authenticated Orinoco account is required.")
        server = ServerReference(
            customer_id=authenticated_user_id,
            server_id=server_id,
            game="minecraft_java",
        )
        context = CheckContext(
            tenant_id=str(authenticated_user_id),
            resource_id=server.server_id,
        )
        spec = game_server_status_check(
            self._adapter,
            server,
            cache_ttl_seconds=0.0,
        )
        report = await self._coordinator.investigate(
            context,
            [spec],
            max_level=1,
        )
        return report.final_result


def build_pterodactyl_minecraft_status_service(
    *,
    database_path,
) -> MinecraftJavaStatusService:
    """Build the status service with encrypted Pterodactyl credentials and approvals."""
    from orinoco.hosting.minecraft_resolver import (
        build_pterodactyl_minecraft_endpoint_resolver,
    )

    resolver = build_pterodactyl_minecraft_endpoint_resolver(
        database_path=database_path
    )
    adapter = MinecraftJavaAdapter(endpoint_resolver=resolver)
    return MinecraftJavaStatusService(adapter=adapter)



class MinecraftBedrockStatusService:
    """Run one tenant-scoped Bedrock RakNet status check."""

    def __init__(
        self,
        *,
        adapter: MinecraftBedrockAdapter,
        coordinator: InvestigationCoordinator | None = None,
        enabled: bool | None = None,
    ) -> None:
        if not isinstance(adapter, MinecraftBedrockAdapter):
            raise TypeError("A trusted Minecraft Bedrock adapter is required.")
        self._adapter = adapter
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

    async def check(self, *, authenticated_user_id: int, server_id: str) -> CheckResult:
        if not self._enabled:
            return CheckResult(status="unsupported")
        if (
            not isinstance(authenticated_user_id, int)
            or isinstance(authenticated_user_id, bool)
            or authenticated_user_id < 1
        ):
            raise PermissionError("An authenticated Orinoco account is required.")
        server = ServerReference(
            customer_id=authenticated_user_id,
            server_id=server_id,
            game="minecraft_bedrock",
        )
        context = CheckContext(
            tenant_id=str(authenticated_user_id),
            resource_id=server.server_id,
        )
        spec = game_server_status_check(
            self._adapter,
            server,
            cache_ttl_seconds=0.0,
        )
        report = await self._coordinator.investigate(
            context,
            [spec],
            max_level=1,
        )
        return report.final_result


def build_pterodactyl_minecraft_bedrock_status_service(
    *,
    database_path,
) -> MinecraftBedrockStatusService:
    """Build Bedrock status with encrypted Panel credentials and UDP approval checks."""
    from orinoco.hosting.minecraft_resolver import (
        build_pterodactyl_minecraft_endpoint_resolver,
    )

    resolver = build_pterodactyl_minecraft_endpoint_resolver(
        database_path=database_path
    )
    adapter = MinecraftBedrockAdapter(endpoint_resolver=resolver)
    return MinecraftBedrockStatusService(adapter=adapter)
