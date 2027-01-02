"""Create and verify a fresh customer Game Panel backup before server changes.

This layer deliberately does not delete old backups or perform an update. A
caller must obtain customer confirmation before any capacity-recovery deletion.
"""
from __future__ import annotations

import asyncio
import math
import re
from collections.abc import Awaitable, Callable
from typing import Any

from orinoco.hosting.pterodactyl import (
    PterodactylError,
    create_server_backup,
    list_server_backups,
)

_BACKUP_UUID = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
    r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)


class BackupVerificationError(PterodactylError):
    """A fresh backup could not be proven complete and successful."""


def _find_backup(backups: object, backup_uuid: str) -> dict[str, Any] | None:
    if not isinstance(backups, list):
        raise BackupVerificationError("The Game Panel backup inventory is invalid.")
    matches: list[dict[str, Any]] = []
    for item in backups:
        if not isinstance(item, dict):
            raise BackupVerificationError("The Game Panel backup inventory contains an invalid record.")
        item_uuid = item.get("uuid")
        if not isinstance(item_uuid, str) or not _BACKUP_UUID.fullmatch(item_uuid):
            raise BackupVerificationError("The Game Panel backup inventory contains an invalid identifier.")
        if item_uuid == backup_uuid:
            matches.append(item)
    if len(matches) > 1:
        raise BackupVerificationError("The Game Panel returned duplicate backup records.")
    return matches[0] if matches else None


async def wait_for_verified_backup(
    origin: str,
    token: str,
    identifier: str,
    backup_uuid: str,
    *,
    timeout_seconds: int = 600,
    poll_interval_seconds: float = 5.0,
    list_backups: Callable[..., Awaitable[list[dict[str, object]]]] = list_server_backups,
) -> dict[str, object]:
    """Poll one exact backup until provider metadata proves successful completion.

    Missing, failed, malformed, or timed-out backups fail closed. The function
    never treats a successful create response as proof of completed backup.
    """
    if not isinstance(backup_uuid, str) or not _BACKUP_UUID.fullmatch(backup_uuid):
        raise BackupVerificationError("The new backup identifier is invalid.")
    if (
        isinstance(timeout_seconds, bool) or not isinstance(timeout_seconds, int)
        or not 1 <= timeout_seconds <= 1800
        or isinstance(poll_interval_seconds, bool)
        or not isinstance(poll_interval_seconds, (int, float))
        or not math.isfinite(poll_interval_seconds)
        or not 0.25 <= poll_interval_seconds <= 30
    ):
        raise BackupVerificationError("The backup verification timing is invalid.")

    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout_seconds
    while True:
        try:
            inventory = await list_backups(origin, token, identifier)
        except PterodactylError as exc:
            raise BackupVerificationError(
                "The new backup could not be verified against the Game Panel."
            ) from exc
        backup = _find_backup(inventory, backup_uuid)
        if backup is not None:
            status = backup.get("status")
            if status == "failed":
                raise BackupVerificationError("The Game Panel reported that the new backup failed.")
            if status == "completed":
                if backup.get("is_successful") is True:
                    return backup
                raise BackupVerificationError(
                    "The Game Panel marked the backup complete but did not confirm success."
                )
            if status != "in_progress":
                raise BackupVerificationError("The Game Panel returned an unknown backup state.")
        remaining = deadline - loop.time()
        if remaining <= 0:
            raise BackupVerificationError(
                "The new backup did not reach verified completion before the safety timeout."
            )
        await asyncio.sleep(min(float(poll_interval_seconds), remaining))


async def create_and_verify_server_backup(
    origin: str,
    token: str,
    identifier: str,
    *,
    name: str,
    timeout_seconds: int = 600,
    poll_interval_seconds: float = 5.0,
    create_backup: Callable[..., Awaitable[dict[str, object]]] = create_server_backup,
    list_backups: Callable[..., Awaitable[list[dict[str, object]]]] = list_server_backups,
) -> dict[str, object]:
    """Create a backup and return only after the same UUID is verified successful."""
    try:
        created = await create_backup(origin, token, identifier, name=name)
    except PterodactylError as exc:
        raise BackupVerificationError(
            "The Game Panel could not start a fresh server backup."
        ) from exc
    if not isinstance(created, dict):
        raise BackupVerificationError("The Game Panel returned an invalid new-backup record.")
    backup_uuid = created.get("uuid")
    if not isinstance(backup_uuid, str):
        raise BackupVerificationError("The Game Panel did not identify the new backup.")
    return await wait_for_verified_backup(
        origin,
        token,
        identifier,
        backup_uuid,
        timeout_seconds=timeout_seconds,
        poll_interval_seconds=poll_interval_seconds,
        list_backups=list_backups,
    )
