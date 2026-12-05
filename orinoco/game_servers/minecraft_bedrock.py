"""Bounded, read-only Minecraft Bedrock RakNet unconnected-ping transport.

Only an approved provider endpoint is accepted. DNS answers are validated and
pinned to a numeric public IP before a UDP datagram is sent.
"""
from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import re
import socket
import struct
from collections import OrderedDict
from dataclasses import dataclass
from time import monotonic

from orinoco.game_servers.minecraft_java import (
    ApprovedGameEndpoint,
    GameQueryRateLimited,
    GameQueryTimeout,
    GameQueryUnavailable,
    UnsafeGameEndpoint,
)

RAKNET_MAGIC = bytes.fromhex("00ffff00fefefefefdfdfdfd12345678")
UNCONNECTED_PING_ID = 0x01
UNCONNECTED_PONG_ID = 0x1C
MAX_RESPONSE_BYTES = 4096
MAX_MOTD_BYTES = 2048


class MinecraftBedrockProtocolError(ValueError):
    """Raised when a RakNet unconnected-pong packet is malformed."""


@dataclass(frozen=True, slots=True)
class MinecraftBedrockStatus:
    """Sanitised Bedrock status fields; remote MOTD text is not forwarded."""

    players_online: int | None
    players_max: int | None
    version: str | None


def parse_unconnected_pong(packet: bytes) -> MinecraftBedrockStatus:
    """Parse RakNet Unconnected Pong and retain only bounded numeric/version data."""
    if not isinstance(packet, bytes) or len(packet) < 35 or len(packet) > MAX_RESPONSE_BYTES:
        raise MinecraftBedrockProtocolError("Bedrock status response has an invalid size.")
    if packet[0] != UNCONNECTED_PONG_ID:
        raise MinecraftBedrockProtocolError("Unexpected RakNet response identifier.")
    if packet[17:33] != RAKNET_MAGIC:
        raise MinecraftBedrockProtocolError("RakNet response magic does not match.")
    motd_length = struct.unpack(">H", packet[33:35])[0]
    if motd_length < 1 or motd_length > MAX_MOTD_BYTES or 35 + motd_length != len(packet):
        raise MinecraftBedrockProtocolError("Bedrock status string length is invalid.")
    try:
        motd = packet[35:].decode("utf-8")
    except UnicodeDecodeError:
        raise MinecraftBedrockProtocolError("Bedrock status string is not valid UTF-8.") from None

    # Bedrock's legacy status string is semicolon-delimited:
    # MCPE;name;protocol;version;online;max;server-id;...
    fields = motd.split(";")
    if len(fields) < 6 or fields[0] != "MCPE":
        raise MinecraftBedrockProtocolError("Bedrock status string has an unknown format.")

    def parse_count(value: str) -> int | None:
        if not value.isascii() or not value.isdecimal() or len(value) > 7:
            return None
        number = int(value)
        return number if 0 <= number <= 1_000_000 else None

    online = parse_count(fields[4])
    maximum = parse_count(fields[5])
    if online is not None and maximum is not None and online > maximum:
        raise MinecraftBedrockProtocolError("Bedrock player counts are inconsistent.")
    version_value = fields[3].strip()
    # The server controls this field. Keep only a short, plain version token;
    # never forward control characters or instruction-like multiline text.
    version = (
        version_value
        if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 .+_-]{0,63}", version_value)
        else None
    )
    return MinecraftBedrockStatus(online, maximum, version)


class _PongProtocol(asyncio.DatagramProtocol):
    def __init__(self) -> None:
        self.transport: asyncio.DatagramTransport | None = None
        self.future: asyncio.Future[bytes] | None = None

    def connection_made(self, transport) -> None:
        self.transport = transport

    def datagram_received(self, data: bytes, addr) -> None:
        if self.future is not None and not self.future.done():
            self.future.set_result(bytes(data[:MAX_RESPONSE_BYTES + 1]))

    def error_received(self, exc) -> None:
        if self.future is not None and not self.future.done():
            self.future.set_exception(OSError("UDP status query failed."))

    def connection_lost(self, exc) -> None:
        if exc is not None and self.future is not None and not self.future.done():
            self.future.set_exception(OSError("UDP status query failed."))


class MinecraftBedrockStatusClient:
    """Read-only RakNet ping client with public-IP pinning and bounded load."""

    def __init__(
        self,
        *,
        timeout_seconds: float = 3.0,
        connect_timeout_seconds: float = 2.0,
        min_interval_seconds: float = 2.0,
        max_tracked_targets: int = 2048,
        max_concurrent: int = 8,
    ) -> None:
        self.timeout_seconds = max(0.5, min(float(timeout_seconds), 10.0))
        self.connect_timeout_seconds = max(0.5, min(float(connect_timeout_seconds), 5.0))
        self.min_interval_seconds = max(1.0, min(float(min_interval_seconds), 60.0))
        self._max_tracked_targets = max(32, min(int(max_tracked_targets), 8192))
        self._last_queries: OrderedDict[str, float] = OrderedDict()
        self._semaphore = asyncio.Semaphore(max(1, min(int(max_concurrent), 32)))

    async def _resolve_public_address(self, hostname: str, port: int) -> tuple[int, str]:
        try:
            records = await asyncio.wait_for(
                asyncio.get_running_loop().getaddrinfo(
                    hostname, port, type=socket.SOCK_DGRAM, proto=socket.IPPROTO_UDP
                ),
                timeout=self.connect_timeout_seconds,
            )
        except (OSError, asyncio.TimeoutError):
            raise GameQueryUnavailable("The approved Bedrock endpoint could not be resolved.") from None
        candidates: list[tuple[int, str]] = []
        for family, _kind, _proto, _canonname, sockaddr in records:
            if family not in (socket.AF_INET, socket.AF_INET6):
                raise UnsafeGameEndpoint("The approved Bedrock endpoint resolved to an unsupported address family.")
            address_text = sockaddr[0].split("%", 1)[0]
            try:
                address = ipaddress.ip_address(address_text)
            except ValueError:
                raise UnsafeGameEndpoint("The approved Bedrock endpoint resolved to an invalid address.") from None
            if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
                address = address.ipv4_mapped
                family = socket.AF_INET
            if not address.is_global:
                raise UnsafeGameEndpoint("The approved Bedrock endpoint must resolve only to public IP addresses.")
            candidate = (family, str(address))
            if candidate not in candidates:
                candidates.append(candidate)
        if not candidates:
            raise GameQueryUnavailable("The approved Bedrock endpoint has no usable address.")
        candidates.sort(key=lambda item: 0 if item[0] == socket.AF_INET else 1)
        return candidates[0]

    async def _admit_target(self, endpoint: ApprovedGameEndpoint) -> None:
        key = hashlib.sha256(
            f"{endpoint.tenant_id}:{endpoint.resource_id}:{endpoint.hostname.casefold()}:{endpoint.port}".encode()
        ).hexdigest()
        now = monotonic()
        previous = self._last_queries.get(key)
        if previous is not None and now - previous < self.min_interval_seconds:
            raise GameQueryRateLimited("This Bedrock server was checked too recently.")
        self._last_queries[key] = now
        self._last_queries.move_to_end(key)
        while len(self._last_queries) > self._max_tracked_targets:
            self._last_queries.popitem(last=False)

    async def query_manual(
        self,
        *,
        authenticated_user_id: int,
        hostname: str,
        port: int = 19132,
        connect_hostname: str | None = None,
    ) -> MinecraftBedrockStatus:
        """Run one explicitly requested public status check for an authenticated user.

        This grants no management access and creates no persistent approval. The
        authenticated request authorises this single read-only UDP query; normal
        DNS validation, public-address checks, address pinning and rate limits
        still apply before a datagram is sent.
        """
        if (
            not isinstance(authenticated_user_id, int)
            or isinstance(authenticated_user_id, bool)
            or authenticated_user_id < 1
        ):
            raise PermissionError("An authenticated Orinoco account is required.")
        if not isinstance(hostname, str) or not hostname or len(hostname) > 253:
            raise UnsafeGameEndpoint("A valid public hostname or IP address is required.")
        if not isinstance(port, int) or isinstance(port, bool) or not 1 <= port <= 65535:
            raise UnsafeGameEndpoint("The Minecraft Bedrock server port must be between 1 and 65535.")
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

    async def query(self, endpoint: ApprovedGameEndpoint) -> MinecraftBedrockStatus:
        """Ping one trusted endpoint; callers must resolve ownership/approval first."""
        if not isinstance(endpoint, ApprovedGameEndpoint):
            raise TypeError("query requires an ApprovedGameEndpoint")
        await self._admit_target(endpoint)
        async with self._semaphore:
            family, numeric_address = await self._resolve_public_address(
                endpoint.connect_hostname or endpoint.hostname, endpoint.port
            )
            loop = asyncio.get_running_loop()
            protocol = _PongProtocol()
            transport = None
            try:
                transport, _ = await asyncio.wait_for(
                    loop.create_datagram_endpoint(
                        lambda: protocol,
                        remote_addr=(numeric_address, endpoint.port),
                        family=family,
                    ),
                    timeout=self.connect_timeout_seconds,
                )
                protocol.future = loop.create_future()
                client_guid = 0x4F52494E4F434F
                packet = (
                    bytes([UNCONNECTED_PING_ID])
                    + struct.pack(">Q", int(monotonic() * 1000) & 0xFFFFFFFFFFFFFFFF)
                    + RAKNET_MAGIC
                    + struct.pack(">Q", client_guid)
                )
                transport.sendto(packet)
                response = await asyncio.wait_for(protocol.future, timeout=self.timeout_seconds)
                return parse_unconnected_pong(response)
            except asyncio.TimeoutError:
                raise GameQueryTimeout("The Bedrock status query timed out.") from None
            except OSError:
                raise GameQueryUnavailable("The approved Bedrock status endpoint is unavailable.") from None
            finally:
                if transport is not None:
                    transport.close()
