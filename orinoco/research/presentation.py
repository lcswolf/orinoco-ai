"""Formatting helpers for public research references across transports."""
from __future__ import annotations

from urllib.parse import urlparse


def format_research_sources(
    answer: str,
    sources: list[dict[str, str]],
    business_sources: list[dict[str, str]] | None = None,
) -> str:
    """Append bounded public research and operator business links to a chat reply."""
    research_lines: list[str] = []
    business_lines: list[str] = []

    def safe_line(source: object, *, business: bool) -> str | None:
        if not isinstance(source, dict):
            return None
        title = source.get("title")
        raw_url = source.get("url")
        if not isinstance(title, str) or not isinstance(raw_url, str):
            return None
        try:
            parsed = urlparse(raw_url)
            _ = parsed.port
        except ValueError:
            return None
        allowed_schemes = {"https"} if business else {"http", "https"}
        if (
            parsed.scheme not in allowed_schemes
            or not parsed.hostname
            or parsed.username
            or parsed.password
        ):
            return None
        safe_title = " ".join(title.split())[:140].replace("[", "(").replace("]", ")")
        if not business:
            published_date = source.get("published_date")
            if isinstance(published_date, str) and published_date.strip():
                safe_title += " (published/updated " + " ".join(published_date.split())[:80] + ")"
        if business and source.get("source_type") == "whmcs":
            safe_title += " — WHMCS order page"
        return f"- {safe_title}: <{raw_url[:2048]}>"

    for source in sources[:5]:
        line = safe_line(source, business=False)
        if line:
            research_lines.append(line)
    for source in (business_sources or [])[:8]:
        line = safe_line(source, business=True)
        if line:
            business_lines.append(line)

    sections = []
    if research_lines:
        sections.append("Sources:\n" + "\n".join(research_lines))
    if business_lines:
        sections.append("Business links:\n" + "\n".join(business_lines))
    return answer.rstrip() + ("\n\n" + "\n\n".join(sections) if sections else "")
