"""Bounded, read-only Valve A2S_INFO UDP transport.

Only an ApprovedGameEndpoint from the trusted Pterodactyl resolver is accepted.
DNS answers are validated as a whole and the connected UDP socket uses a pinned
numeric address. One challenge retry is permitted on the same connected socket.
"""
from __future__ import annotations

import asyncio
import ipaddress
import socket
from collections import OrderedDict
from dataclasses import dataclass
from time import monotonic
from typing import Callable

from orinoco.game_servers.a2s import (
    A2SChallengeRequired,
    A2SInfo,
    A2SProtocolError,
    MAX_A2S_PACKET_BYTES,
    parse_a2s_info,
)
from orinoco.game_servers.minecraft_java import ApprovedGameEndpoint

A2S_INFO_REQUEST = b"\xff\xff\xff\xff\x54Source Engine Query\x00"
MAX_CHALLENGE_ATTEMPTS = 1


class A2SQueryTimeout(TimeoutError):
    """The approved A2S query exceeded its deadline."""


class A2SQueryUnavailable(ConnectionError):
    """The approved A2S endpoint could not be reached."""


class A2SUnsafeEndpoint(ValueError):
    """The approved endpoint did not resolve exclusively to public addresses."""


class A2SRateLimited(RuntimeError):
    """The target was queried more frequently than permitted."""


@dataclass(frozen=True, slots=True)
class RustA2SStatus:
    """Only bounded numeric facts are exposed; server-controlled strings stay local."""

    app_id: int
    game_id: int | None
    players_online: int
    players_max: int
    bots: int


class RustA2SInfoClient:
    """Perform one bounded A2S_INFO query using an exact approved UDP endpoint."""

    def __init__(
        self,
        *,
        timeout_seconds: float = 3.0,
        resolve_timeout_seconds: float = 1.0,
        min_interval_seconds: float = 2.0,
        max_concurrent_queries: int = 4,
        max_tracked_targets: int = 2048,
        getaddrinfo: Callable | None = None,
        socket_factory: Callable | None = None,
    ) -> None:
        if not 0.2 <= timeout_seconds <= 10:
            raise ValueError("timeout_seconds must be between 0.2 and 10")
        if not 0.05 <= resolve_timeout_seconds <= timeout_seconds:
            raise ValueError("resolve_timeout_seconds must be within the query timeout")
        if not 0 <= min_interval_seconds <= 60:
            raise ValueError("min_interval_seconds must be between 0 and 60")
        if not 1 <= max_concurrent_queries <= 32:
            raise ValueError("max_concurrent_queries must be between 1 and 32")
        if not 1 <= max_tracked_targets <= 10000:
            raise ValueError("max_tracked_targets must be between 1 and 10000")
        self.timeout_seconds = timeout_seconds
        self.resolve_timeout_seconds = resolve_timeout_seconds
        self.min_interval_seconds = min_interval_seconds
        self._max_tracked_targets = max_tracked_targets
        self._getaddrinfo_override = getaddrinfo
        self._socket_factory = socket_factory or socket.socket
        self._last_queries: OrderedDict[tuple[str, str, str, int], float] = OrderedDict()
        self._rate_lock = asyncio.Lock()
        self._semaphore = asyncio.Semaphore(max_concurrent_queries)

    async def _resolve_public_address(self, hostname: str, port: int) -> tuple[int, str]:
        loop = asyncio.get_running_loop()
        try:
            if self._getaddrinfo_override is None:
                records = await asyncio.wait_for(
                    loop.getaddrinfo(
                        hostname, port, type=socket.SOCK_DGRAM, proto=socket.IPPROTO_UDP
                    ),
                    timeout=self.resolve_timeout_seconds,
                )
            else:
                records = await asyncio.wait_for(
                    self._getaddrinfo_override(hostname, port),
                    timeout=self.resolve_timeout_seconds,
                )
        except asyncio.TimeoutError:
            raise A2SQueryTimeout("The approved A2S endpoint lookup timed out.") from None
        except OSError:
            raise A2SQueryUnavailable("The approved A2S endpoint could not be resolved.") from None
        if not records:
            raise A2SQueryUnavailable("The approved A2S endpoint could not be resolved.")

        candidates: list[tuple[int, str]] = []
        for record in records:
            try:
                family, _kind, _proto, _canonname, sockaddr = record
                if family not in (socket.AF_INET, socket.AF_INET6):
                    raise A2SUnsafeEndpoint("The approved A2S endpoint resolved to an unsupported address family.")
                raw_address = sockaddr[0].split("%", 1)[0]
                address = ipaddress.ip_address(raw_address)
            except (IndexError, TypeError, ValueError):
                raise A2SUnsafeEndpoint("The approved A2S endpoint resolved to an invalid address.") from None
            if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
                address = address.ipv4_mapped
                family = socket.AF_INET
            if not address.is_global:
                raise A2SUnsafeEndpoint("The approved A2S endpoint must resolve only to public IP addresses.")
            candidate = (family, str(address))
            if candidate not in candidates:
                candidates.append(candidate)
        if not candidates:
            raise A2SQueryUnavailable("The approved A2S endpoint has no usable address.")
        candidates.sort(key=lambda item: 0 if item[0] == socket.AF_INET else 1)
        return candidates[0]

    async def _admit_target(self, endpoint: ApprovedGameEndpoint) -> None:
        if self.min_interval_seconds <= 0:
            return
        key = (endpoint.tenant_id, endpoint.resource_id, endpoint.hostname, endpoint.port)
        async with self._rate_lock:
            now = monotonic()
            previous = self._last_queries.get(key)
            if previous is not None and now - previous < self.min_interval_seconds:
                raise A2SRateLimited("The Rust server was queried too recently.")
            self._last_queries[key] = now
            self._last_queries.move_to_end(key)
            while len(self._last_queries) > self._max_tracked_targets:
                self._last_queries.popitem(last=False)

    async def _receive_response(self, sock: socket.socket) -> bytes:
        loop = asyncio.get_running_loop()
        try:
            packet = await asyncio.wait_for(
                loop.sock_recv(sock, MAX_A2S_PACKET_BYTES + 1),
                timeout=self.timeout_seconds,
            )
        except asyncio.TimeoutError:
            raise A2SQueryTimeout("The approved Rust status query timed out.") from None
        except OSError:
            raise A2SQueryUnavailable("The approved Rust status endpoint is unavailable.") from None
        if not packet or len(packet) > MAX_A2S_PACKET_BYTES:
            raise A2SProtocolError("A2S response is empty or exceeds the packet limit.")
        return packet

    async def _query_once(self, endpoint: ApprovedGameEndpoint) -> A2SInfo:
        family, numeric_address = await self._resolve_public_address(
            endpoint.hostname, endpoint.port
        )
        if family == socket.AF_INET6:
            sockaddr = (numeric_address, endpoint.port, 0, 0)
        else:
            sockaddr = (numeric_address, endpoint.port)

        sock = self._socket_factory(family, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        try:
            sock.setblocking(False)
            # A connected UDP socket restricts both sends and receives to the
            # single DNS-validated numeric address and exact approved port.
            sock.connect(sockaddr)
            loop = asyncio.get_running_loop()
            try:
                await asyncio.wait_for(
                    loop.sock_sendto(sock, A2S_INFO_REQUEST, sockaddr),
                    timeout=self.timeout_seconds,
                )
            except asyncio.TimeoutError:
                raise A2SQueryTimeout("The approved Rust status query timed out.") from None
            except OSError:
                raise A2SQueryUnavailable("The approved Rust status endpoint is unavailable.") from None

            packet = await self._receive_response(sock)
            if len(packet) >= 5 and packet[:5] == b"\xff\xff\xff\xff\x41":
                if len(packet) != 9:
                    raise A2SProtocolError("A2S challenge response has an invalid length.")
                challenge = packet[5:9]
                try:
                    await asyncio.wait_for(
                        loop.sock_sendto(sock, A2S_INFO_REQUEST + challenge, sockaddr),
                        timeout=self.timeout_seconds,
                    )
                except asyncio.TimeoutError:
                    raise A2SQueryTimeout("The approved Rust status query timed out.") from None
                except OSError:
                    raise A2SQueryUnavailable("The approved Rust status endpoint is unavailable.") from None
                packet = await self._receive_response(sock)
                if len(packet) >= 5 and packet[:5] == b"\xff\xff\xff\xff\x41":
                    raise A2SProtocolError("A2S server requested more than one challenge exchange.")

            return parse_a2s_info(packet)
        finally:
            sock.close()

    async def query(self, endpoint: ApprovedGameEndpoint) -> RustA2SStatus:
        """Query only an exact, trusted, operator-approved UDP endpoint."""
        if not isinstance(endpoint, ApprovedGameEndpoint):
            raise TypeError("query requires an ApprovedGameEndpoint")
        if (
            not endpoint.approval_id
            or endpoint.protocol != "valve-a2s-info"
            or endpoint.transport != "udp"
        ):
            raise PermissionError("A Rust Valve A2S UDP approval is required.")
        await self._admit_target(endpoint)
        async with self._semaphore:
            try:
                info = await asyncio.wait_for(
                    self._query_once(endpoint),
                    timeout=self.timeout_seconds * (MAX_CHALLENGE_ATTEMPTS + 1)
                    + self.resolve_timeout_seconds,
                )
            except asyncio.TimeoutError:
                raise A2SQueryTimeout("The approved Rust status query timed out.") from None
            except OSError:
                raise A2SQueryUnavailable("The approved Rust status endpoint is unavailable.") from None
        return RustA2SStatus(
            app_id=info.app_id,
            game_id=info.game_id,
            players_online=info.players,
            players_max=info.max_players,
            bots=info.bots,
        )
