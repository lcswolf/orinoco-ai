"""Injectable read-only status refresh for Ask Orinoco support."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Awaitable, Callable


@dataclass(frozen=True)
class SupportStatusRefresh:
    """Result of one bounded, read-only resource refresh."""

    status: Any
    summary: str
    error_type: str | None = None


async def refresh_support_status(
    *,
    panel_origin: str,
    client_token: str,
    server_identifier: str,
    stale_snapshot: str,
    refresh_resources: Callable[[str, str, str], Awaitable[Any]],
    format_summary: Callable[[Any], str],
) -> SupportStatusRefresh:
    """Refresh one already-authorised server, retaining stale context on failure.

    Access checks must be completed by the caller immediately before this helper.
    The injected refresh function is read-only; this helper has no mutation path.
    """
    try:
        status = await refresh_resources(panel_origin, client_token, server_identifier)
    except Exception as exc:
        return SupportStatusRefresh(
            status=None,
            summary=(
                "Live status refresh unavailable. Last verified menu snapshot: "
                f"{stale_snapshot}. Treat this snapshot as potentially stale; "
                "do not present it as current."
            ),
            error_type=type(exc).__name__,
        )
    return SupportStatusRefresh(status=status, summary=format_summary(status))
