"""Injectable read-only game-server workload assessment for Discord support."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any


async def assess_support_workload(
    *,
    service_factory: Callable[..., Any],
    authenticated_user_id: int,
    server_id: str,
    server_setup: dict[str, Any],
    game: str,
    database_path: Any,
) -> Any:
    """Build the approved read-only assessor and classify one exact linked server."""
    service = service_factory(database_path=database_path)
    return await service.assess_workload(
        authenticated_user_id=authenticated_user_id,
        server_id=server_id,
        egg=server_setup,
        game=game,
    )
