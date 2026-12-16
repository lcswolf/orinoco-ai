"""Fail-closed Pterodactyl to approved game-server endpoint resolver.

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
MINECRAFT_BEDROCK_PROTOCOL = "raknet-unconnected-ping"
MINECRAFT_BEDROCK_TRANSPORT = "udp"
RUST_A2S_PROTOCOL = "valve-a2s-info"
RUST_A2S_TRANSPORT = "udp"

_GAME_PROTOCOLS = {
    "minecraft_java": (MINECRAFT_JAVA_PROTOCOL, MINECRAFT_JAVA_TRANSPORT),
    "minecraft_bedrock": (MINECRAFT_BEDROCK_PROTOCOL, MINECRAFT_BEDROCK_TRANSPORT),
    "rust": (RUST_A2S_PROTOCOL, RUST_A2S_TRANSPORT),
}


def _protocol_for_game(game: str) -> tuple[str, str]:
    try:
        return _GAME_PROTOCOLS[game]
    except (KeyError, TypeError):
        raise PermissionError("A customer-owned supported game server is required.") from None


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


class PterodactylGameServerEndpointResolver:
    """Resolve only a fresh, customer-owned, operator-approved game-server target.

    `approval_lookup` must read the durable operator approval store. It is
    deliberately mandatory: Pterodactyl visibility or a default allocation
    never grants network permission. The approval must bind the tenant,
    resource, protocol, transport, exact IP and port, and expiry.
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

    async def request_endpoint_approval(
        self,
        server: ServerReference,
        *,
        hostname: str,
        port: int,
        database_path: Any,
        expires_in_seconds: int = 3600,
    ):
        """Create a pending admin approval for one exact current Pterodactyl allocation.

        This performs provider metadata reads only. It never contacts the game
        endpoint. The caller must be an authenticated Orinoco account and must
        present an allocation target selected from the returned server metadata.
        """
        from orinoco.approvals.policy import OperationClass, OperationIntent
        from orinoco.approvals.store import create_approval_request

        if not isinstance(server, ServerReference):
            raise PermissionError("A customer-owned supported game server is required.")
        protocol, transport = _protocol_for_game(server.game)
        if not isinstance(hostname, str) or not hostname or len(hostname) > 64:
            raise ValueError("A valid allocation IP address is required.")
        if (
            not isinstance(port, int)
            or isinstance(port, bool)
            or not 1 <= port <= 65535
        ):
            raise ValueError("A valid allocation port is required.")
        try:
            address = ipaddress.ip_address(hostname)
        except ValueError:
            raise ValueError("Only canonical IP-literal allocations can be approved.") from None
        if not address.is_global or str(address) != hostname:
            raise PermissionError("Only canonical public allocation addresses can be approved.")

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
        if sum(
            1 for item in servers
            if isinstance(item, dict) and item.get("identifier") == server.server_id
        ) != 1:
            raise PermissionError("This server is not uniquely visible to the linked Pterodactyl account.")
        if not self._same_credential(
            self._credential_loader(server.customer_id), original
        ) or self._origin_provider() != origin:
            raise PermissionError("The Pterodactyl account changed during endpoint approval setup.")

        allocations = await self._allocation_lister(origin, token, server.server_id)
        if not any(
            isinstance(item, dict)
            and item.get("ip") == str(address)
            and item.get("port") == port
            for item in allocations[:32]
        ):
            raise PermissionError("That address and port are not an allocation for this server.")

        if not self._same_credential(
            self._credential_loader(server.customer_id), original
        ) or self._origin_provider() != origin:
            raise PermissionError("The Pterodactyl account changed during endpoint approval setup.")

        intent = OperationIntent(
            requester_id=str(server.customer_id),
            tenant_id=str(server.customer_id),
            provider_id="pterodactyl",
            resource_id=server.server_id,
            operation="game_server.endpoint.approve",
            operation_class=OperationClass.REVERSIBLE,
            required_capability="game_server_status",
            payload={
                "protocol": protocol,
                "transport": transport,
                "hostname": str(address),
                "port": port,
            },
            policy_version="game-server-endpoint-v1",
        )
        return create_approval_request(
            server.customer_id,
            intent,
            expires_in_seconds=expires_in_seconds,
            database_path=database_path,
        )

    async def __call__(self, server: ServerReference) -> ApprovedGameEndpoint:
        if not isinstance(server, ServerReference):
            raise TypeError("A validated server reference is required.")
        protocol, transport = _protocol_for_game(server.game)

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
                protocol=protocol,
                transport=transport,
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
                and record.protocol == protocol
                and record.transport == transport
                and record.hostname == target[0]
                and record.port == target[1]
                and record.expires_at.tzinfo is not None
                and record.expires_at > now
            ):
                approved.append(record)

        # Ambiguous approved destinations fail closed; an operator must narrow
        # the approval to one exact target rather than relying on default order.
        if len(approved) != 1:
            raise PermissionError("There is no single, current operator-approved game-server endpoint.")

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
            protocol=record.protocol,
            transport=record.transport,
        )



def build_operator_approval_lookup(*, database_path: Any) -> ApprovalLookup:
    """Adapt durable Orinoco approvals to exact, repeatable endpoint permissions.

    The customer owns the approval request, but the approval store requires an
    active administrator to approve/revoke the special endpoint operation.
    Approved records remain valid only until their short expiry or revocation.
    """
    from orinoco.approvals.policy import OperationClass, OperationIntent
    from orinoco.approvals.store import ApprovalStatus, find_approved_requests

    async def lookup(
        *,
        tenant_id: str,
        resource_id: str,
        protocol: str,
        transport: str,
        hostname: str,
        port: int,
    ) -> EndpointApproval | None:
        try:
            owner_user_id = int(tenant_id)
        except (TypeError, ValueError):
            return None
        if owner_user_id < 1:
            return None

        intent = OperationIntent(
            requester_id=str(owner_user_id),
            tenant_id=tenant_id,
            provider_id="pterodactyl",
            resource_id=resource_id,
            operation="game_server.endpoint.approve",
            operation_class=OperationClass.REVERSIBLE,
            required_capability="game_server_status",
            payload={
                "protocol": protocol,
                "transport": transport,
                "hostname": hostname,
                "port": port,
            },
            policy_version="game-server-endpoint-v1",
        )
        matches = find_approved_requests(
            owner_user_id,
            intent.canonical_digest(),
            database_path=database_path,
        )
        # Duplicate matching approvals are ambiguous and must be resolved by
        # an operator rather than selecting one implicitly.
        if len(matches) != 1:
            return None
        request = matches[0]
        if (
            request.status is not ApprovalStatus.APPROVED
            or request.owner_user_id != owner_user_id
            or request.intent_digest != intent.canonical_digest()
            or request.decided_by_user_id is None
        ):
            return None
        try:
            expires_at = datetime.fromisoformat(request.expires_at)
        except (TypeError, ValueError):
            return None
        if expires_at.tzinfo is None or expires_at <= datetime.now(timezone.utc):
            return None
        return EndpointApproval(
            approval_id=request.approval_id,
            tenant_id=tenant_id,
            resource_id=resource_id,
            protocol=protocol,
            transport=transport,
            hostname=hostname,
            port=port,
            approved=True,
            expires_at=expires_at,
        )

    return lookup


def build_pterodactyl_minecraft_endpoint_resolver(
    *,
    database_path: Any,
    approval_lookup: ApprovalLookup | None = None,
) -> PterodactylGameServerEndpointResolver:
    """Build the resolver using encrypted per-user credentials and durable approvals.

    The default approval lookup uses the durable owner-scoped approval store.
    Tests and alternative deployments may inject a compatible trusted lookup.
    """
    from orinoco.db import get_hosting_client_credential
    from orinoco.hosting.credentials import decrypt_client_token
    from orinoco.hosting.pterodactyl import (
        configured_panel_origin,
        get_server_allocations,
        list_accessible_servers,
    )

    trusted_lookup = approval_lookup or build_operator_approval_lookup(
        database_path=database_path
    )
    return PterodactylGameServerEndpointResolver(
        credential_loader=lambda user_id: get_hosting_client_credential(
            user_id, database_path=database_path
        ),
        token_decryptor=decrypt_client_token,
        origin_provider=configured_panel_origin,
        server_lister=list_accessible_servers,
        allocation_lister=get_server_allocations,
        approval_lookup=trusted_lookup,
    )


# Preserve the original Minecraft names for existing callers while exposing
# the shared resolver under a provider- and game-neutral name.
PterodactylMinecraftEndpointResolver = PterodactylGameServerEndpointResolver
build_pterodactyl_game_server_endpoint_resolver = build_pterodactyl_minecraft_endpoint_resolver
