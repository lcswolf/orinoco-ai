"""Optional hosting-provider integrations for Orinoco."""

from orinoco.hosting.minecraft_resolver import (
    EndpointApproval,
    PterodactylMinecraftEndpointResolver,
    build_pterodactyl_minecraft_endpoint_resolver,
)

__all__ = [
    "EndpointApproval",
    "PterodactylMinecraftEndpointResolver",
    "build_pterodactyl_minecraft_endpoint_resolver",
]
