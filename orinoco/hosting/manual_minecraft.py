"""Authenticated, one-off Minecraft Java and Bedrock status checks for manual targets."""
from __future__ import annotations

from datetime import datetime, timezone

import ipaddress
import re

import dns.asyncresolver
import dns.exception
import dns.resolver

from orinoco.runtime_settings import get_runtime_setting
from dataclasses import dataclass

from orinoco.game_servers.minecraft_bedrock import (
    MinecraftBedrockProtocolError,
    MinecraftBedrockStatusClient,
)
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
    explicit_port: bool = False


def parse_manual_minecraft_target(
    message: str,
    *,
    default_port: int = _DEFAULT_PORT,
) -> ManualMinecraftTarget | None:
    """Extract exactly one explicit public host target from a ping/status request."""
    if not isinstance(message, str) or not _INTENT.search(message):
        return None
    matches = list(_TARGET.finditer(message))
    # A dotted software version can resemble an IPv4 address. Never interpret
    # a version/build/release token as a network target, even when the sentence
    # also contains words such as "up to date" or "check the status".
    filtered_matches = []
    for candidate in matches:
        host = candidate.group("host")
        prefix = message[max(0, candidate.start() - 48):candidate.start()].casefold()
        is_dotted_quad = bool(re.fullmatch(r"\d{1,3}(?:\.\d{1,3}){3}", host))
        version_context = bool(
            re.search(r"\b(?:version|build|release|patch)\s*$", prefix)
            or (
                re.search(r"\b(?:minecraft|bedrock|java)\s*$", prefix)
                and re.search(r"\b(?:version|build|release)\b", prefix)
            )
        )
        if not (is_dotted_quad and version_context):
            filtered_matches.append(candidate)
    matches = filtered_matches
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
    port = default_port if raw_port is None else int(raw_port)
    if not 1 <= port <= 65535:
        raise ValueError("The Minecraft server port must be between 1 and 65535.")
    return ManualMinecraftTarget(
        hostname=hostname,
        port=port,
        explicit_port=raw_port is not None,
    )


async def _resolve_java_srv_target(hostname: str) -> tuple[str, int] | None:
    """Resolve the standard Java Minecraft SRV record, without trusting its target."""
    try:
        answers = await dns.asyncresolver.resolve(
            f"_minecraft._tcp.{hostname}",
            "SRV",
            lifetime=2.0,
            search=False,
        )
    except (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer):
        return None
    except (dns.exception.Timeout, dns.resolver.NoNameservers):
        raise GameQueryUnavailable(
            "The Minecraft SRV record could not be checked."
        ) from None

    records = []
    for answer in answers:
        target = str(answer.target).rstrip(".")
        port = int(answer.port)
        priority = int(answer.priority)
        weight = int(answer.weight)
        if target == ".":
            raise GameQueryUnavailable(
                "The Minecraft domain explicitly has no available Java service."
            )
        if not target or len(target) > 253 or not 1 <= port <= 65535:
            raise GameQueryUnavailable("The Minecraft SRV record is invalid.")
        records.append((priority, -weight, target.casefold(), target, port))
    if not records:
        return None
    records.sort()
    _priority, _weight, _key, target, port = records[0]
    return target, port


_BEDROCK_CLIENT = MinecraftBedrockStatusClient()
_CLIENT = MinecraftJavaStatusClient(
    timeout_seconds=2.5,
    connect_timeout_seconds=1.0,
    min_interval_seconds=5.0,
    max_concurrent_queries=4,
)


def _enabled() -> bool:
    return bool(get_runtime_setting("modules.game_server_status"))


def format_manual_minecraft_reply(reference: str, message: str) -> str:
    """Render a verified one-off result with its target and completion timestamp."""
    try:
        target = parse_manual_minecraft_target(message)
    except ValueError:
        target = None
    target_line = f"Target: {target.hostname}" if target is not None else "Target: supplied address"
    checked_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    return f"{reference}\\n{target_line}\\nChecked at: {checked_at}"


async def build_manual_minecraft_reference(
    *,
    message: str,
    authenticated_user_id: int,
) -> str | None:
    """Perform a bounded public Java or Bedrock status query when explicitly requested."""
    is_bedrock = bool(
        re.search(r"\b(?:bedrock|pocket edition|mcpe)\b", message, re.IGNORECASE)
    )
    try:
        target = parse_manual_minecraft_target(
            message,
            default_port=19132 if is_bedrock else _DEFAULT_PORT,
        )
    except ValueError:
        game_label = "Minecraft Bedrock" if is_bedrock else "Minecraft Java"
        return (
            f"Manual {game_label} status check: the supplied address or port "
            "is invalid. Use a valid public IP/domain and a port from 1 to 65535."
        )
    if target is None:
        return None
    if not _enabled():
        game_label = "Minecraft Bedrock" if is_bedrock else "Minecraft Java"
        return (
            f"Manual {game_label} status check: disabled by the administrator. "
            "Do not claim that a network check was performed."
        )

    if is_bedrock:
        try:
            result = await _BEDROCK_CLIENT.query_manual(
                authenticated_user_id=authenticated_user_id,
                hostname=target.hostname,
                port=target.port,
            )
        except UnsafeGameEndpoint:
            return (
                "Manual Minecraft Bedrock status check: blocked because the target is "
                "not a safe public internet destination. No connection was made."
            )
        except GameQueryRateLimited:
            return (
                "Manual Minecraft Bedrock status check: rate limited. The same target "
                "was checked recently; no new connection was made."
            )
        except GameQueryTimeout:
            return (
                "Manual Minecraft Bedrock status check: timed out. The server state "
                "is unknown; a timeout does not prove that it is offline."
            )
        except GameQueryUnavailable:
            return (
                "Manual Minecraft Bedrock status check: the host could not be resolved "
                "or the UDP endpoint could not be reached. This does not prove the "
                "server is stopped."
            )
        except MinecraftBedrockProtocolError:
            return (
                "Manual Minecraft Bedrock status check: the endpoint responded, but it "
                "did not provide a valid RakNet Unconnected Pong response."
            )
        player_summary = (
            f"players online {result.players_online} of {result.players_max}"
            if isinstance(result.players_online, int)
            and isinstance(result.players_max, int)
            else "player counts unavailable"
        )
        version_summary = f"; version {result.version}" if result.version else ""
        return (
            "Verified manual Minecraft Bedrock status response: online and responding "
            f"to RakNet Unconnected Ping on UDP port {target.port}; "
            f"{player_summary}{version_summary}. "
            "This is a one-off public status check only, not permission to manage the server."
        )

    connect_hostname = None
    query_port = target.port
    try:
        ipaddress.ip_address(target.hostname)
        target_is_ip = True
    except ValueError:
        target_is_ip = False
    if not target.explicit_port and not target_is_ip:
        try:
            srv_target = await _resolve_java_srv_target(target.hostname)
        except GameQueryUnavailable:
            return (
                "Manual Minecraft Java status check: DNS could not verify the "
                "Minecraft SRV record. The server state is unknown."
            )
        if srv_target is not None:
            connect_hostname, query_port = srv_target

    try:
        result = await _CLIENT.query_manual(
            authenticated_user_id=authenticated_user_id,
            hostname=target.hostname,
            port=query_port,
            connect_hostname=connect_hostname,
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
        f"to Server List Ping on port {query_port}; {player_summary}. "
        "This is a one-off public status check only, not permission to manage the server."
    )
