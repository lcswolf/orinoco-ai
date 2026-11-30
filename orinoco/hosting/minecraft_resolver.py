"""Fail-closed Pterodactyl to approved Minecraft Java endpoint resolver.

This service deliberately accepts only an opaque ServerReference. It fetches
credentials from the authenticated Orinoco account, rechecks that account's
current Client API server list, obtains allocation metadata, and requires a
separate, exact, unexpired operator approval before constructing an endpoint.
All provider and approval dependencies are injected so tests remain offline.
"""
from __future__ import annotations

import ipaddress
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from orinoco.game_servers.contracts import ServerReference
from orinoco.game_servers.minecraft_java import ApprovedGameEndpoint

MINECRAFT_JAVA_PROTOCOL = "minecraft-java-status"
MINECRAFT_JAVA_TRANSPORT = "tcp"


@dataclass(frozen=True, slots=True)
class EndpointApproval:
    """Trusted approval-store result for one exact network destination."""

    approval_id: str
    tenant_id: str
    resource_id: str
    protocol: str
    transport: str
    hostname: str
    port: int
    approved: bool
    expires_at: datetime


CredentialLoader = Callable[[int], Mapping[str, Any] | None]
TokenDecryptor = Callable[[str], str]
OriginProvider = Callable[[], str]
ServerLister = Callable[[str, str], Awaitable[list[dict[str, object]]]]
AllocationLister = Callable[[str, str, str], Awaitable[list[dict[str, object]]]]
ApprovalLookup = Callable[..., Awaitable[EndpointApproval | None]]


class PterodactylMinecraftEndpointResolver:
    """Resolve only a fresh, customer-owned, operator-approved Minecraft target.

    `approval_lookup` must read the durable operator approval store. It is
    deliberately mandatory: Pterodactyl visibility or a default allocation
    never grants network permission. The approval must bind the tenant,
    resource, protocol, TCP transport, exact IP and port, and expiry.
    """

    def __init__(
        self,
        *,
        credential_loader: CredentialLoader,
        token_decryptor: TokenDecryptor,
        origin_provider: OriginProvider,
        server_lister: ServerLister,
        allocation_lister: AllocationLister,
        approval_lookup: ApprovalLookup,
    ) -> None:
        dependencies = (
            credential_loader,
            token_decryptor,
            origin_provider,
            server_lister,
            allocation_lister,
            approval_lookup,
        )
        if any(not callable(item) for item in dependencies):
            raise TypeError("All trusted Pterodactyl and approval dependencies are required.")
        self._credential_loader = credential_loader
        self._token_decryptor = token_decryptor
        self._origin_provider = origin_provider
        self._server_lister = server_lister
        self._allocation_lister = allocation_lister
        self._approval_lookup = approval_lookup

    @staticmethod
    def _same_credential(
        current: Mapping[str, Any] | None,
        original: Mapping[str, Any],
    ) -> bool:
        return bool(
            current is not None
            and current.get("panel_origin") == original.get("panel_origin")
            and current.get("encrypted_token") == original.get("encrypted_token")
        )

    async def __call__(self, server: ServerReference) -> ApprovedGameEndpoint:
        if not isinstance(server, ServerReference):
            raise TypeError("A validated server reference is required.")
        if server.game != "minecraft_java":
            raise PermissionError("This resolver supports Minecraft Java only.")

        # The customer ID is supplied by the authenticated Orinoco service layer,
        # never by chat or model-generated endpoint fields.
        original = self._credential_loader(server.customer_id)
        if not isinstance(original, Mapping):
            raise PermissionError("This Orinoco account has no linked Pterodactyl credential.")

        origin = self._origin_provider()
        if origin != original.get("panel_origin"):
            raise PermissionError("The configured Panel origin changed; reconnect the account.")

        encrypted_token = original.get("encrypted_token")
        if not isinstance(encrypted_token, str) or not encrypted_token:
            raise PermissionError("The Pterodactyl credential is unavailable.")
        token = self._token_decryptor(encrypted_token)
        if not isinstance(token, str) or not token:
            raise PermissionError("The Pterodactyl credential could not be decrypted.")

        servers = await self._server_lister(origin, token)
        matching_servers = [
            item for item in servers
            if isinstance(item, dict) and item.get("identifier") == server.server_id
        ]
        if len(matching_servers) != 1:
            raise PermissionError("This server is not uniquely visible to the linked Pterodactyl account.")

        # A disconnect, key replacement or origin change revokes the in-flight read.
        if not self._same_credential(
            self._credential_loader(server.customer_id), original
        ) or self._origin_provider() != origin:
            raise PermissionError("The Pterodactyl account changed during endpoint resolution.")

        allocations = await self._allocation_lister(origin, token, server.server_id)

        # Recheck again after allocation metadata has been fetched.
        if not self._same_credential(
            self._credential_loader(server.customer_id), original
        ) or self._origin_provider() != origin:
            raise PermissionError("The Pterodactyl account changed during endpoint resolution.")

        approved: list[EndpointApproval] = []
        seen: set[tuple[str, int]] = set()
        for allocation in allocations[:32]:
            if not isinstance(allocation, dict):
                continue
            raw_ip = allocation.get("ip")
            port = allocation.get("port")
            if (
                not isinstance(raw_ip, str)
                or not isinstance(port, int)
                or isinstance(port, bool)
                or not 1 <= port <= 65535
            ):
                continue
            try:
                address = ipaddress.ip_address(raw_ip)
            except ValueError:
                continue
            # Private, loopback, link-local, documentation and reserved ranges
            # are rejected here as well as by the transport's DNS guard.
            if not address.is_global:
                continue
            target = (str(address), port)
            if target in seen:
                continue
            seen.add(target)

            record = await self._approval_lookup(
                tenant_id=str(server.customer_id),
                resource_id=server.server_id,
                protocol=MINECRAFT_JAVA_PROTOCOL,
                transport=MINECRAFT_JAVA_TRANSPORT,
                hostname=target[0],
                port=target[1],
            )
            if not isinstance(record, EndpointApproval):
                continue
            now = datetime.now(timezone.utc)
            if (
                record.approved is True
                and record.approval_id
                and record.tenant_id == str(server.customer_id)
                and record.resource_id == server.server_id
                and record.protocol == MINECRAFT_JAVA_PROTOCOL
                and record.transport == MINECRAFT_JAVA_TRANSPORT
                and record.hostname == target[0]
                and record.port == target[1]
                and record.expires_at.tzinfo is not None
                and record.expires_at > now
            ):
                approved.append(record)

        # Ambiguous approved destinations fail closed; an operator must narrow
        # the approval to one exact target rather than relying on default order.
        if len(approved) != 1:
            raise PermissionError("There is no single, current operator-approved Minecraft Java endpoint.")

        record = approved[0]
        # Last revocation check immediately before constructing the transport token.
        if not self._same_credential(
            self._credential_loader(server.customer_id), original
        ) or self._origin_provider() != origin:
            raise PermissionError("The Pterodactyl account changed during endpoint resolution.")

        return ApprovedGameEndpoint(
            tenant_id=record.tenant_id,
            resource_id=record.resource_id,
            hostname=record.hostname,
            port=record.port,
            approval_id=record.approval_id,
        )

def build_pterodactyl_minecraft_endpoint_resolver(
    *,
    database_path: Any,
    approval_lookup: ApprovalLookup,
) -> PterodactylMinecraftEndpointResolver:
    """Build the resolver using Orinoco's encrypted per-user Panel credentials.

    The approval lookup remains a mandatory injected dependency because the
    current hosting credential alone is not permission to contact a game port.
    The caller must supply the durable operator approval-store implementation.
    """
    from orinoco.db import get_hosting_client_credential
    from orinoco.hosting.credentials import decrypt_client_token
    from orinoco.hosting.pterodactyl import (
        configured_panel_origin,
        get_server_allocations,
        list_accessible_servers,
    )

    return PterodactylMinecraftEndpointResolver(
        credential_loader=lambda user_id: get_hosting_client_credential(
            user_id, database_path=database_path
        ),
        token_decryptor=decrypt_client_token,
        origin_provider=configured_panel_origin,
        server_lister=list_accessible_servers,
        allocation_lister=get_server_allocations,
        approval_lookup=approval_lookup,
    )
