"""Bounded, receive-only Pterodactyl console snapshot transport.

Only the documented auth and send-logs requests are emitted. Console command,
power and state-change events are intentionally absent from this module.
"""
from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from datetime import UTC, datetime

import aiohttp

from orinoco.hosting.console_snapshot import (
    MAX_CONSOLE_CHARS,
    MAX_CONSOLE_LINES,
    consume_console_event,
)
from orinoco.hosting.pterodactyl import (
    PterodactylAuthenticationError,
    PterodactylError,
    get_server_websocket_credentials,
)

CAPTURE_SECONDS = 4.0
QUIET_SECONDS = 0.75
MAX_MESSAGE_BYTES = 8192
MAX_CONSOLE_BYTES = 24_000


@dataclass(frozen=True, slots=True)
class ConsoleSnapshot:
    """Sanitised private console excerpt and capture metadata."""

    captured_at: datetime
    source: str
    lines: tuple[str, ...]
    line_count: int
    byte_count: int
    truncated: bool
    provider_status: str


async def capture_console_snapshot(
    origin: str,
    client_token: str,
    server_identifier: str,
    *,
    max_lines: int = MAX_CONSOLE_LINES,
    max_chars: int = MAX_CONSOLE_CHARS,
    capture_seconds: float = CAPTURE_SECONDS,
) -> ConsoleSnapshot:
    """Capture a short, redacted console excerpt after fresh permission checks."""
    if (
        isinstance(capture_seconds, bool)
        or not isinstance(capture_seconds, (int, float))
        or not 0.25 <= capture_seconds <= CAPTURE_SECONDS
    ):
        raise ValueError("Console capture duration is outside the supported bounds.")

    credentials = await get_server_websocket_credentials(
        origin, client_token, server_identifier
    )
    lines: list[str] = []
    captured_at = datetime.now(UTC)
    truncated = False
    authenticated = False
    requested_logs = False
    output_seen = False
    deadline = asyncio.get_running_loop().time() + float(capture_seconds)
    quiet_deadline: float | None = None

    timeout = aiohttp.ClientTimeout(total=CAPTURE_SECONDS + 2.0, connect=3.0)
    try:
        async with aiohttp.ClientSession(timeout=timeout, trust_env=False) as session:
            async with session.ws_connect(
                credentials["socket"],
                timeout=3.0,
                receive_timeout=CAPTURE_SECONDS + 1.0,
                heartbeat=None,
                max_msg_size=MAX_MESSAGE_BYTES,
                autoclose=True,
                autoping=True,
            ) as socket:
                # These are the only outbound protocol events permitted here.
                await socket.send_json({"event": "auth", "args": [credentials["token"]]})
                while asyncio.get_running_loop().time() < deadline:
                    remaining = deadline - asyncio.get_running_loop().time()
                    if quiet_deadline is not None:
                        remaining = min(remaining, max(0.01, quiet_deadline - asyncio.get_running_loop().time()))
                    try:
                        message = await asyncio.wait_for(socket.receive(), timeout=remaining)
                    except asyncio.TimeoutError:
                        if output_seen and quiet_deadline is not None:
                            break
                        raise PterodactylError("The Game Panel console connection timed out.") from None
                    if message.type in {aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSING}:
                        break
                    if message.type == aiohttp.WSMsgType.ERROR:
                        raise PterodactylError("The Game Panel console connection ended unexpectedly.")
                    if message.type != aiohttp.WSMsgType.TEXT:
                        raise PterodactylError("The Game Panel sent an unsupported console message.")
                    raw = message.data
                    if not isinstance(raw, str) or len(raw.encode("utf-8", errors="replace")) > MAX_MESSAGE_BYTES:
                        raise PterodactylError("The Game Panel console message exceeded the safety limit.")
                    try:
                        payload = json.loads(raw)
                    except (TypeError, ValueError):
                        raise PterodactylError("The Game Panel sent malformed console data.") from None
                    if not isinstance(payload, dict):
                        raise PterodactylError("The Game Panel sent malformed console data.")
                    event = payload.get("event")
                    if event == "auth success":
                        authenticated = True
                        if not requested_logs:
                            await socket.send_json({"event": "send logs", "args": []})
                            requested_logs = True
                        continue
                    if event in {"token expiring", "token expired"}:
                        raise PterodactylAuthenticationError(
                            "The Game Panel console session token expired during capture."
                        )
                    before = len(lines)
                    try:
                        result = consume_console_event(
                            payload, lines, max_lines=max_lines, max_chars=max_chars
                        )
                    except (TypeError, ValueError):
                        raise PterodactylError("The Game Panel sent an unsupported console event.") from None
                    if result == "truncated":
                        truncated = True
                        break
                    if len(lines) > before:
                        output_seen = True
                        quiet_deadline = asyncio.get_running_loop().time() + QUIET_SECONDS
                    current_bytes = sum(len(line.encode("utf-8")) for line in lines)
                    if current_bytes > MAX_CONSOLE_BYTES:
                        remaining = MAX_CONSOLE_BYTES
                        bounded_lines: list[str] = []
                        for line in lines:
                            encoded = line.encode("utf-8")
                            if len(encoded) <= remaining:
                                bounded_lines.append(line)
                                remaining -= len(encoded)
                            else:
                                if remaining:
                                    bounded_lines.append(encoded[:remaining].decode("utf-8", errors="ignore"))
                                truncated = True
                                break
                        lines[:] = bounded_lines
                        truncated = True
                        break
                    if len(lines) >= max_lines or sum(len(line) for line in lines) >= max_chars:
                        truncated = True
                        break
                if not authenticated:
                    raise PterodactylAuthenticationError(
                        "The Game Panel did not authenticate the console session."
                    )
                if not requested_logs:
                    raise PterodactylError("The Game Panel did not accept the console history request.")
    except (PterodactylError, PterodactylAuthenticationError):
        raise
    except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError):
        # Never surface provider exception text: it may contain URLs or tokens.
        raise PterodactylError("Orinoco could not safely collect the Game Panel console snapshot.") from None

    byte_count = sum(len(line.encode("utf-8")) for line in lines)
    return ConsoleSnapshot(
        captured_at=captured_at,
        source="pterodactyl_client_websocket",
        lines=tuple(lines),
        line_count=len(lines),
        byte_count=byte_count,
        truncated=truncated,
        provider_status="captured" if lines else "no_console_output",
    )
