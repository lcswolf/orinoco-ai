"""Bounded Minecraft Java Server List Ping transport.

Only provider-resolved, explicitly approved endpoints may reach this client.
DNS is resolved once and the socket connects to the validated numeric address,
preventing a second hostname lookup between validation and connection.
"""
from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import socket
from collections import OrderedDict
from dataclasses import dataclass
from time import monotonic

from orinoco.game_servers.query import (
    GameQueryProtocolError,
    MinecraftJavaStatus,
    encode_varint,
    parse_status_response,
)

MAX_HOST_LENGTH = 253
MAX_RESPONSE_BYTES = 65_536
MAX_VARINT_BYTES = 5


class UnsafeGameEndpoint(ValueError):
    """The supplied endpoint is not a safe, approved public destination."""


class GameQueryTimeout(TimeoutError):
    """The status query exceeded its configured deadline."""


class GameQueryUnavailable(ConnectionError):
    """The approved game query endpoint could not be reached."""


class GameQueryRateLimited(RuntimeError):
    """A target was queried more frequently than the configured interval."""


@dataclass(frozen=True, slots=True)
class ApprovedGameEndpoint:
    """Provider-authorised endpoint resolved from an opaque server reference.

    Instances must be created only by a trusted hosting/provider resolver after
    checking tenant ownership and operator approval. Chat/model input must never
    be used to populate these fields.
    """

    tenant_id: str
    resource_id: str
    hostname: str
    port: int
    approval_id: str
    connect_hostname: str | None = None
    protocol: str | None = None
    transport: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.tenant_id, str) or not self.tenant_id or len(self.tenant_id) > 128:
            raise UnsafeGameEndpoint("A valid tenant scope is required.")
        if not isinstance(self.resource_id, str) or not self.resource_id or len(self.resource_id) > 128:
            raise UnsafeGameEndpoint("A valid resource scope is required.")
        if not isinstance(self.approval_id, str) or not self.approval_id or len(self.approval_id) > 128:
            raise UnsafeGameEndpoint("An operator-approved endpoint is required.")
        if not isinstance(self.port, int) or isinstance(self.port, bool) or not 1 <= self.port <= 65535:
            raise UnsafeGameEndpoint("The approved endpoint port is invalid.")
        if not isinstance(self.hostname, str) or not self.hostname or len(self.hostname) > MAX_HOST_LENGTH:
            raise UnsafeGameEndpoint("The approved endpoint hostname is invalid.")
        if self.hostname != self.hostname.strip() or any(char in self.hostname for char in "/\\@?#"):
            raise UnsafeGameEndpoint("The approved endpoint must be a bare hostname.")
        if self.connect_hostname is not None:
            if (
                not isinstance(self.connect_hostname, str)
                or not self.connect_hostname
                or len(self.connect_hostname) > MAX_HOST_LENGTH
                or self.connect_hostname != self.connect_hostname.strip()
                or any(char in self.connect_hostname for char in "/\\@?#")
            ):
                raise UnsafeGameEndpoint("The approved connection hostname is invalid.")
            try:
                encoded_target = self.connect_hostname.encode("idna")
            except UnicodeError:
                raise UnsafeGameEndpoint("The approved connection hostname is invalid.") from None
            labels = self.connect_hostname.removesuffix(".").split(".")
            if (
                not encoded_target
                or len(encoded_target) > MAX_HOST_LENGTH
                or not labels
                or any(
                    not label
                    or len(label) > 63
                    or label.startswith("-")
                    or label.endswith("-")
                    or not all(char.isalnum() or char == "-" for char in label)
                    for label in labels
                )
            ):
                raise UnsafeGameEndpoint("The approved connection hostname is invalid.")
        try:
            encoded_hostname = self.hostname.encode("idna")
        except UnicodeError:
            raise UnsafeGameEndpoint("The approved endpoint hostname is invalid.") from None
        if not encoded_hostname or len(encoded_hostname) > MAX_HOST_LENGTH:
            raise UnsafeGameEndpoint("The approved endpoint hostname is invalid.")
        try:
            ipaddress.ip_address(self.hostname)
        except ValueError:
            if self.hostname.endswith(".."):
                raise UnsafeGameEndpoint("The approved endpoint hostname is invalid.")
            labels = self.hostname.removesuffix(".").split(".")
            if not labels or any(
                not label
                or len(label) > 63
                or label.startswith("-")
                or label.endswith("-")
                or not all(char.isalnum() or char == "-" for char in label)
                for label in labels
            ):
                raise UnsafeGameEndpoint("The approved endpoint hostname is invalid.") from None


def _handshake_packet(hostname: str, port: int, protocol_version: int) -> bytes:
    host = hostname.encode("idna")
    if not host or len(host) > MAX_HOST_LENGTH:
        raise UnsafeGameEndpoint("The approved endpoint hostname is invalid.")
    handshake = (
        encode_varint(0)
        + encode_varint(protocol_version)
        + encode_varint(len(host))
        + host
        + port.to_bytes(2, "big")
        + encode_varint(1)
    )
    return encode_varint(len(handshake)) + handshake


async def _read_varint(reader: asyncio.StreamReader) -> tuple[int, bytes]:
    value = 0
    raw = bytearray()
    for index in range(MAX_VARINT_BYTES):
        part = await reader.readexactly(1)
        byte = part[0]
        raw.extend(part)
        value |= (byte & 0x7F) << (7 * index)
        if not byte & 0x80:
            if value > 0x7FFFFFFF:
                raise GameQueryProtocolError("Minecraft response length is invalid.")
            return value, bytes(raw)
    raise GameQueryProtocolError("Minecraft response VarInt is too long.")


class MinecraftJavaStatusClient:
    """Perform one bounded, read-only Minecraft Java status query."""

    def __init__(
        self,
        *,
        timeout_seconds: float = 2.5,
        connect_timeout_seconds: float = 1.0,
        protocol_version: int = 769,
        max_response_bytes: int = MAX_RESPONSE_BYTES,
        min_interval_seconds: float = 1.0,
        max_concurrent_queries: int = 8,
        max_tracked_targets: int = 2048,
    ) -> None:
        if not 0.1 <= timeout_seconds <= 10:
            raise ValueError("timeout_seconds must be between 0.1 and 10")
        if not 0.05 <= connect_timeout_seconds <= timeout_seconds:
            raise ValueError("connect_timeout_seconds must be within the query timeout")
        if not isinstance(protocol_version, int) or isinstance(protocol_version, bool) or not 0 <= protocol_version <= 0x7FFFFFFF:
            raise ValueError("protocol_version must be a non-negative 32-bit integer")
        if not 1 <= max_response_bytes <= MAX_RESPONSE_BYTES:
            raise ValueError("max_response_bytes must be between 1 and 65536")
        if not 0 <= min_interval_seconds <= 60:
            raise ValueError("min_interval_seconds must be between 0 and 60")
        if not 1 <= max_concurrent_queries <= 64:
            raise ValueError("max_concurrent_queries must be between 1 and 64")
        if not 1 <= max_tracked_targets <= 10000:
            raise ValueError("max_tracked_targets must be between 1 and 10000")
        self.timeout_seconds = timeout_seconds
        self.connect_timeout_seconds = connect_timeout_seconds
        self.protocol_version = protocol_version
        self.max_response_bytes = max_response_bytes
        self.min_interval_seconds = min_interval_seconds
        self._max_tracked_targets = max_tracked_targets
        self._last_queries: OrderedDict[tuple[str, str, str], float] = OrderedDict()
        self._rate_lock = asyncio.Lock()
        self._semaphore = asyncio.Semaphore(max_concurrent_queries)

    async def _admit_target(self, endpoint: ApprovedGameEndpoint) -> None:
        if self.min_interval_seconds <= 0:
            return
        key = (endpoint.tenant_id, endpoint.resource_id, endpoint.approval_id)
        async with self._rate_lock:
            now = monotonic()
            previous = self._last_queries.get(key)
            if previous is not None and now - previous < self.min_interval_seconds:
                raise GameQueryRateLimited("The game server was queried too recently.")
            self._last_queries[key] = now
            self._last_queries.move_to_end(key)
            while len(self._last_queries) > self._max_tracked_targets:
                self._last_queries.popitem(last=False)

    async def _getaddrinfo(self, hostname: str, port: int):
        loop = asyncio.get_running_loop()
        return await loop.getaddrinfo(
            hostname,
            port,
            type=socket.SOCK_STREAM,
            proto=socket.IPPROTO_TCP,
        )

    async def _resolve_public_address(self, hostname: str, port: int) -> tuple[int, str]:
        try:
            records = await self._getaddrinfo(hostname, port)
        except (OSError, asyncio.TimeoutError):
            raise GameQueryUnavailable("The approved game endpoint could not be resolved.") from None
        if not records:
            raise GameQueryUnavailable("The approved game endpoint could not be resolved.")

        # Reject the entire DNS answer if any address is non-public. Connect to
        # the selected numeric IP below, never to the hostname a second time.
        candidates: list[tuple[int, str]] = []
        for family, _kind, _proto, _canonname, sockaddr in records:
            if family not in (socket.AF_INET, socket.AF_INET6):
                raise UnsafeGameEndpoint("The approved endpoint resolved to an unsupported address family.")
            address_text = sockaddr[0].split("%", 1)[0]
            try:
                address = ipaddress.ip_address(address_text)
            except ValueError:
                raise UnsafeGameEndpoint("The approved endpoint resolved to an invalid address.") from None
            if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
                address = address.ipv4_mapped
                family = socket.AF_INET
            if not address.is_global:
                raise UnsafeGameEndpoint("The approved endpoint must resolve only to public IP addresses.")
            candidate = (family, str(address))
            if candidate not in candidates:
                candidates.append(candidate)
        if not candidates:
            raise GameQueryUnavailable("The approved game endpoint has no usable address.")
        candidates.sort(key=lambda item: 0 if item[0] == socket.AF_INET else 1)
        return candidates[0]

    async def query_manual(
        self,
        *,
        authenticated_user_id: int,
        hostname: str,
        port: int = 25565,
        connect_hostname: str | None = None,
    ) -> MinecraftJavaStatus:
        """Run one explicitly requested public status check for an authenticated user.

        This grants no management access and creates no persistent approval. The
        authenticated request authorises this single read-only query; the normal
        DNS validation, public-address checks, address pinning and rate limits
        still apply before a socket is opened.
        """
        if (
            not isinstance(authenticated_user_id, int)
            or isinstance(authenticated_user_id, bool)
            or authenticated_user_id < 1
        ):
            raise PermissionError("An authenticated Orinoco account is required.")
        if not isinstance(hostname, str) or not hostname or len(hostname) > MAX_HOST_LENGTH:
            raise UnsafeGameEndpoint("A valid public hostname or IP address is required.")
        if not isinstance(port, int) or isinstance(port, bool) or not 1 <= port <= 65535:
            raise UnsafeGameEndpoint("The Minecraft server port must be between 1 and 65535.")
        if all(character in "0123456789." for character in hostname):
            try:
                ipaddress.IPv4Address(hostname)
            except ipaddress.AddressValueError:
                raise UnsafeGameEndpoint("The IPv4 address is invalid.") from None
        target_key = hashlib.sha256(
            f"{hostname.casefold()}:{port}".encode("utf-8")
        ).hexdigest()[:32]
        endpoint = ApprovedGameEndpoint(
            tenant_id=str(authenticated_user_id),
            resource_id=f"manual-{target_key}",
            hostname=hostname,
            port=port,
            approval_id="authenticated-manual-status-request",
            connect_hostname=connect_hostname,
        )
        return await self.query(endpoint)

    async def query(self, endpoint: ApprovedGameEndpoint) -> MinecraftJavaStatus:
        """Query an approved endpoint; never accepts a raw host/port pair."""
        if not isinstance(endpoint, ApprovedGameEndpoint):
            raise TypeError("query requires an ApprovedGameEndpoint")

        async def perform() -> MinecraftJavaStatus:
            family, numeric_address = await self._resolve_public_address(
                endpoint.connect_hostname or endpoint.hostname,
                endpoint.port,
            )
            try:
                reader, writer = await asyncio.wait_for(
                    asyncio.open_connection(
                        host=numeric_address,
                        port=endpoint.port,
                        family=family,
                        limit=self.max_response_bytes + 5,
                    ),
                    timeout=self.connect_timeout_seconds,
                )
            except asyncio.TimeoutError:
                raise GameQueryTimeout("The game status connection timed out.") from None
            except OSError:
                raise GameQueryUnavailable("The approved game status endpoint is unavailable.") from None

            try:
                writer.write(_handshake_packet(endpoint.hostname, endpoint.port, self.protocol_version))
                writer.write(b"\x01\x00")  # Status Request packet.
                await writer.drain()

                frame_length, frame_prefix = await _read_varint(reader)
                if frame_length <= 0 or frame_length > self.max_response_bytes:
                    raise GameQueryProtocolError("Minecraft status response exceeds the permitted size.")
                body = await reader.readexactly(frame_length)
                packet = frame_prefix + body
                return parse_status_response(packet)
            finally:
                writer.close()
                try:
                    await asyncio.wait_for(writer.wait_closed(), timeout=0.25)
                except (asyncio.TimeoutError, OSError, RuntimeError):
                    pass

        await self._admit_target(endpoint)
        async def admitted_query() -> MinecraftJavaStatus:
            async with self._semaphore:
                return await perform()

        try:
            return await asyncio.wait_for(admitted_query(), timeout=self.timeout_seconds)
        except asyncio.TimeoutError:
            raise GameQueryTimeout("The game status query timed out.") from None
        except asyncio.IncompleteReadError:
            raise GameQueryProtocolError("Minecraft status response ended unexpectedly.") from None
        except OSError:
            raise GameQueryUnavailable("The approved game status endpoint is unavailable.") from None
