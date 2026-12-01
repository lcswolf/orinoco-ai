"""Authenticated, one-off Minecraft Java status checks for manual targets."""
from __future__ import annotations

import ipaddress
import os
import re
from dataclasses import dataclass

from orinoco.game_servers.minecraft_java import (
    GameQueryRateLimited,
    GameQueryTimeout,
    GameQueryUnavailable,
    MinecraftJavaStatusClient,
    UnsafeGameEndpoint,
)
from orinoco.game_servers.query import GameQueryProtocolError

_DEFAULT_PORT = 25565
_INTENT = re.compile(r"\b(?:ping|check|test|query|status|online|reachable|responding|up)\b", re.IGNORECASE)
_TARGET = re.compile(
    r"(?<![A-Za-z0-9_.-])"
    r"(?P<host>\[[0-9A-Fa-f:.]+\]|(?:\d{1,3}\.){3}\d{1,3}|"
    r"(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,63})"
    r"(?::(?P<port>\d+))?(?![A-Za-z0-9_:/-])"
)


@dataclass(frozen=True, slots=True)
class ManualMinecraftTarget:
    hostname: str
    port: int = _DEFAULT_PORT


def parse_manual_minecraft_target(message: str) -> ManualMinecraftTarget | None:
    """Extract exactly one explicit public host target from a ping/status request."""
    if not isinstance(message, str) or not _INTENT.search(message):
        return None
    matches = list(_TARGET.finditer(message))
    if len(matches) != 1:
        return None
    match = matches[0]
    hostname = match.group("host")
    if hostname.startswith("[") and hostname.endswith("]"):
        try:
            hostname = str(ipaddress.IPv6Address(hostname[1:-1]))
        except ipaddress.AddressValueError:
            raise ValueError("The IPv6 address is invalid.") from None
    elif all(character in "0123456789." for character in hostname):
        try:
            hostname = str(ipaddress.IPv4Address(hostname))
        except ipaddress.AddressValueError:
            raise ValueError("The IPv4 address is invalid.") from None
    raw_port = match.group("port")
    port = _DEFAULT_PORT if raw_port is None else int(raw_port)
    if not 1 <= port <= 65535:
        raise ValueError("The Minecraft server port must be between 1 and 65535.")
    return ManualMinecraftTarget(hostname=hostname, port=port)


_CLIENT = MinecraftJavaStatusClient(
    timeout_seconds=2.5,
    connect_timeout_seconds=1.0,
    min_interval_seconds=5.0,
    max_concurrent_queries=4,
)


def _enabled() -> bool:
    return os.environ.get("ENABLE_GAME_SERVER_STATUS", "false").strip().lower() in {
        "1", "true", "yes", "on",
    }


async def build_manual_minecraft_reference(
    *,
    message: str,
    authenticated_user_id: int,
) -> str | None:
    """Perform a bounded public query only when the user explicitly asks to ping a target."""
    try:
        target = parse_manual_minecraft_target(message)
    except ValueError:
        return (
            "Manual Minecraft Java status check: the supplied address or port "
            "is invalid. Use a valid public IP/domain and a port from 1 to 65535."
        )
    if target is None:
        return None
    if not _enabled():
        return (
            "Manual Minecraft Java status check: disabled by the administrator. "
            "Do not claim that a network check was performed."
        )
    try:
        result = await _CLIENT.query_manual(
            authenticated_user_id=authenticated_user_id,
            hostname=target.hostname,
            port=target.port,
        )
    except UnsafeGameEndpoint:
        return (
            "Manual Minecraft Java status check: blocked because the target is "
            "not a safe public internet destination. No connection was made."
        )
    except GameQueryRateLimited:
        return (
            "Manual Minecraft Java status check: rate limited. The same target "
            "was checked recently; no new connection was made."
        )
    except GameQueryTimeout:
        return (
            "Manual Minecraft Java status check: timed out. The server state "
            "is unknown; a timeout does not prove that it is offline."
        )
    except GameQueryUnavailable:
        return (
            "Manual Minecraft Java status check: the host could not be resolved "
            "or the endpoint could not be reached. This does not prove the game "
            "server is stopped."
        )
    except GameQueryProtocolError:
        return (
            "Manual Minecraft Java status check: the endpoint responded, but it "
            "did not provide a valid Minecraft Java status response."
        )
    player_summary = (
        f"players online {result.players_online} of {result.players_max}"
        if isinstance(result.players_online, int)
        and isinstance(result.players_max, int)
        else "player counts unavailable"
    )
    return (
        "Verified manual Minecraft Java status response: online and responding "
        f"to Server List Ping on port {target.port}; {player_summary}. "
        "This is a one-off public status check only, not permission to manage the server."
    )
