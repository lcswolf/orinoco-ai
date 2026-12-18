"""Injectable, fail-closed access preflight for Discord support requests."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Awaitable, Callable


class SupportAccessDenied(RuntimeError):
    """Raised when the linked customer cannot be revalidated for this server."""


@dataclass(frozen=True)
class SupportAccess:
    """Fresh credentials and account context for one authorised server."""

    linked_user_id: int
    account: Any
    panel_origin: str
    client_token: str


async def revalidate_support_access(
    *,
    discord_user_id: str,
    expected_linked_user_id: int,
    server_identifier: str,
    database_path: str,
    run_sync: Callable[..., Awaitable[Any]],
    get_linked_user: Callable[..., Any],
    get_account: Callable[..., Any],
    get_panel_origin: Callable[[], str],
    decrypt_token: Callable[[str], str],
    list_servers: Callable[[str, str], Awaitable[Any]],
) -> SupportAccess:
    """Re-check identity, configured origin, credentials and exact server access.

    Dependencies are injected so tests exercise the same production policy path
    without Discord, a database, credentials, or a live Game Panel.
    """
    linked_user = await run_sync(
        get_linked_user, discord_user_id, database_path=database_path
    )
    account = await run_sync(
        get_account, discord_user_id, None, database_path=database_path
    )
    if linked_user is None or linked_user != expected_linked_user_id or account is None:
        raise SupportAccessDenied("linked_account_changed")

    try:
        origin = get_panel_origin()
        if origin != str(account["panel_origin"]):
            raise SupportAccessDenied("panel_origin_changed")
        token = decrypt_token(str(account["encrypted_token"]))
    except SupportAccessDenied:
        raise
    except Exception as exc:
        raise SupportAccessDenied("panel_credentials_unavailable") from exc

    try:
        inventory = await list_servers(origin, token)
    except Exception as exc:
        raise SupportAccessDenied("server_inventory_unavailable") from exc

    if not isinstance(inventory, list) or not any(
        isinstance(item, dict)
        and item.get("identifier") == server_identifier
        for item in inventory
    ):
        raise SupportAccessDenied("server_access_revoked")

    return SupportAccess(
        linked_user_id=linked_user,
        account=account,
        panel_origin=origin,
        client_token=token,
    )
