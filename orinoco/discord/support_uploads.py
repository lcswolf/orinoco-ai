"""Injectable pending-upload registration for private Discord support."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any


def register_support_upload(
    *,
    register: Callable[..., Any],
    discord_user_id: str,
    linked_user_id: int,
    server_name: str,
    server_identifier: str,
    original_request: str,
) -> None:
    """Register one bounded follow-up upload without hiding storage failures."""
    if not discord_user_id or not server_identifier or linked_user_id < 1:
        raise ValueError("A verified Discord identity and linked server are required.")
    if not callable(register):
        raise TypeError("A support upload registrar is required.")
    register(
        discord_user_id=discord_user_id,
        linked_user_id=linked_user_id,
        server_name=server_name,
        server_identifier=server_identifier,
        original_request=original_request,
    )
