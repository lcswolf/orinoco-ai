"""Optional hosting-provider integrations for Orinoco."""

from orinoco.hosting.minecraft_status import (
    MinecraftJavaStatusService,
    build_pterodactyl_minecraft_status_service,
)
from orinoco.hosting.minecraft_resolver import (
    EndpointApproval,
    build_operator_approval_lookup,
    PterodactylMinecraftEndpointResolver,
    build_pterodactyl_minecraft_endpoint_resolver,
)

__all__ = [
    "EndpointApproval",
    "MinecraftJavaStatusService",
    "build_pterodactyl_minecraft_status_service",
    "build_operator_approval_lookup",
    "PterodactylMinecraftEndpointResolver",
    "build_pterodactyl_minecraft_endpoint_resolver",
]
