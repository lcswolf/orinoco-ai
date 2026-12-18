"""Injectable read-only Game Panel setup lookup for Ask Orinoco support."""

from __future__ import annotations

from typing import Any, Awaitable, Callable


async def lookup_support_setup(
    *,
    panel_origin: str,
    client_token: str,
    server_identifier: str,
    fetch_setup: Callable[[str, str, str], Awaitable[Any]],
) -> Any:
    """Fetch setup metadata for the exact server already authorised by caller.

    No fallback resource selection or mutation is possible. Provider exceptions
    intentionally propagate so the modal's stage-aware safe error handler owns
    the customer response and correlation logging.
    """
    if not all(isinstance(value, str) and value.strip() for value in (
        panel_origin, client_token, server_identifier
    )):
        raise ValueError("A verified server setup lookup requires complete access context.")
    return await fetch_setup(panel_origin, client_token, server_identifier)
