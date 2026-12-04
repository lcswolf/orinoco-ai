"""Formatting helpers for public research references across transports."""
from __future__ import annotations

from urllib.parse import urlparse


def format_research_sources(answer: str, sources: list[dict[str, str]]) -> str:
    """Append a small, clickable source list to a chat reply."""
    lines: list[str] = []
    for source in sources[:5]:
        if not isinstance(source, dict):
            continue
        title = source.get("title")
        raw_url = source.get("url")
        if not isinstance(title, str) or not isinstance(raw_url, str):
            continue
        try:
            parsed = urlparse(raw_url)
            _ = parsed.port
        except ValueError:
            continue
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username
            or parsed.password
        ):
            continue
        safe_title = " ".join(title.split())[:140].replace("[", "(").replace("]", ")")
        published_date = source.get("published_date")
        date_label = (
            f" (published/updated {published_date[:80]})"
            if isinstance(published_date, str) and published_date.strip()
            else ""
        )
        lines.append(f"- {safe_title}{date_label}: <{raw_url[:2048]}>")
    if not lines:
        return answer
    return answer.rstrip() + "\n\nSources:\n" + "\n".join(lines)
