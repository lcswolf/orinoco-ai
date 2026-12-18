"""Injectable, fail-closed release reference construction for Ask Orinoco."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any


async def build_verified_release_reference(
    *,
    is_request: Callable[[str], bool],
    refresh: Callable[..., Any],
    format_summary: Callable[..., str],
    database_path: Any,
    question: str,
    language: str,
    title: str,
    source_label: str,
    source_field: str,
    safety_instruction: str,
    formatter_accepts_language: bool = True,
) -> str | None:
    """Return a source-backed release reference, or None when not requested.

    Provider and formatting failures deliberately propagate to the caller's
    existing safe failure boundary. No partial or model-memory fallback is
    constructed here.
    """
    if not is_request(question):
        return None

    release_data = await refresh(database_path=database_path)
    to_dict = getattr(release_data, "to_dict", None)
    if not isinstance(release_data, Mapping) and callable(to_dict):
        release_data = to_dict()
    if not isinstance(release_data, Mapping):
        raise ValueError("Release provider returned an invalid record")

    checked_at = release_data.get("checked_at")
    source_value = release_data.get(source_field)
    if not isinstance(checked_at, str) or not checked_at.strip():
        raise ValueError("Release provider omitted its verification timestamp")

    if source_field == "sources":
        if (
            not isinstance(source_value, (list, tuple))
            or not source_value
            or any(not isinstance(item, str) or not item.strip() for item in source_value)
        ):
            raise ValueError("Release provider omitted verified sources")
        source_text = ", ".join(source_value)
    else:
        if not isinstance(source_value, str) or not source_value.strip():
            raise ValueError("Release provider omitted its verified source")
        source_text = source_value

    if formatter_accepts_language:
        summary = format_summary(release_data, language=language)
    else:
        summary = format_summary(release_data)
    if not isinstance(summary, str) or not summary.strip():
        raise ValueError("Release formatter returned an empty summary")

    return (
        f"{title} (checked at {checked_at}):\n"
        f"{summary}\n"
        f"{source_label}: {source_text}. {safety_instruction}"
    )
