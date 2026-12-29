"""Injectable reference construction boundaries for Ask Orinoco."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any


async def build_hosting_support_reference(
    *,
    builder: Callable[..., Awaitable[Any]],
    user_id: int,
    message: str,
    database_path: Any,
) -> Any:
    """Build approved hosting context through the shared hosting reference service."""
    return await builder(
        user_id=user_id,
        message=message,
        database_path=database_path,
    )


def build_knowledge_support_reference(
    *,
    builder: Callable[..., Any],
    message: str,
    server_setup: dict[str, Any] | None,
    database_path: Any,
) -> Any:
    """Build approved knowledge context for the exact selected server setup."""
    return builder(
        message,
        server_egg=server_setup,
        database_path=database_path,
    )
