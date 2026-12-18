"""Injectable private Discord follow-up delivery for Ask Orinoco."""

from __future__ import annotations

from typing import Any


async def deliver_support_answer(*, interaction: Any, content: str) -> Any:
    """Send exactly one ephemeral support result; propagate ambiguous failures.

    The caller owns the response_delivery_attempted guard and must not issue a
    contradictory second response after this boundary has been attempted.
    """
    if not isinstance(content, str) or not content.strip():
        raise ValueError("A non-empty support response is required.")
    return await interaction.followup.send(content, ephemeral=True)
