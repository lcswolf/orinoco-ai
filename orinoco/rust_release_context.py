"""Read-only, source-backed Rust release and update intelligence.

Steam's official Rust news feed is used for dated Facepunch announcements.
It does not provide a reliable public dotted game-version field, so this
module deliberately reports update titles/dates rather than inventing a
semantic version such as 1.17.3.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import UTC, datetime, timedelta
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit
from typing import Any

import httpx

from orinoco.db import _database, get_database_path

RUST_STEAM_APP_ID = 252490
RUST_NEWS_URL = (
    "https://api.steampowered.com/ISteamNews/GetNewsForApp/v2/"
    "?appid=252490&count=20&maxlength=1200&format=json"
)
CACHE_KEY = "rust_release_intelligence"
CACHE_TTL = timedelta(hours=6)
REQUEST_TIMEOUT = httpx.Timeout(12.0, connect=5.0)
USER_AGENT = "Orinoco-AI/0.1 (https://github.com/lcswolf/orinoco-ai)"
logger = logging.getLogger("orinoco.rust_release_intelligence")


class RustReleaseError(RuntimeError):
    """Raised when the official Rust news feed is unavailable or invalid."""


def is_rust_release_request(message: str) -> bool:
    """Recognise current Rust game version, update and changelog questions."""
    text = " ".join(message.casefold().split())
    if not re.search(r"\brust\b", text):
        return False
    return any(term in text for term in (
        "latest", "newest", "current", "up to date", "up-to-date",
        "version", "release", "update", "updates", "changelog",
        "patch notes", "patchnote", "what's new", "what is new",
    ))


class _AnnouncementTextParser(HTMLParser):
    """Extract visible announcement text while ignoring executable/style blocks."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"script", "style"}:
            self._skip_depth += 1
        elif self._skip_depth == 0 and tag in {
            "p", "br", "div", "li", "ul", "ol", "h1", "h2", "h3", "blockquote"
        }:
            self.parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style"} and self._skip_depth:
            self._skip_depth -= 1
        elif self._skip_depth == 0:
            self.parts.append(" ")

    def handle_data(self, data: str) -> None:
        if self._skip_depth == 0:
            self.parts.append(data)


def _clean_text(value: Any, limit: int = 1200) -> str:
    if not isinstance(value, str):
        return ""
    parser = _AnnouncementTextParser()
    try:
        parser.feed(value[:12000])
        parser.close()
    except (AssertionError, ValueError):
        return ""
    return " ".join(" ".join(parser.parts).split())[:limit]


def _is_official_announcement_url(value: object) -> bool:
    """Accept only canonical HTTPS links on the two expected announcement hosts."""
    if not isinstance(value, str) or not value or len(value) > 2048:
        return False
    if any(ord(character) < 32 or character.isspace() for character in value):
        return False
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError:
        return False
    if (
        parsed.scheme != "https"
        or parsed.hostname not in {"rust.facepunch.com", "steamcommunity.com"}
        or parsed.username is not None
        or parsed.password is not None
        or port not in (None, 443)
        or parsed.fragment
        or len(parsed.query) > 512
    ):
        return False
    if parsed.hostname == "rust.facepunch.com":
        return bool(re.fullmatch(r"/news/[A-Za-z0-9][A-Za-z0-9-]{0,119}/?", parsed.path))
    return bool(re.fullmatch(
        r"/games/252490/announcements/detail/[A-Za-z0-9_-]{1,160}/?",
        parsed.path,
    ))


def _parse_news(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise RustReleaseError("Steam returned an invalid Rust news response.")
    appnews = payload.get("appnews")
    items = appnews.get("newsitems") if isinstance(appnews, dict) else None
    if not isinstance(items, list):
        raise RustReleaseError("Steam's Rust news response is missing news items.")

    valid: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        title = _clean_text(item.get("title"), 180)
        url = item.get("url")
        published = item.get("date")
        official_announcement_url = _is_official_announcement_url(url)
        if (
            not title
            or not official_announcement_url
            or isinstance(published, bool)
            or not isinstance(published, int)
            or published <= 0
        ):
            continue
        try:
            published_at = datetime.fromtimestamp(published, UTC)
        except (OverflowError, OSError, ValueError):
            continue
        summary = _clean_text(item.get("contents"), 1200)
        valid.append({
            "title": title,
            "url": url,
            "published_at": published_at.isoformat(),
            "summary": summary,
            "feed_name": _clean_text(item.get("feedname"), 80),
        })
    if not valid:
        raise RustReleaseError("Steam's Rust feed contained no verified Facepunch announcements.")
    latest = max(valid, key=lambda entry: entry["published_at"])
    return {
        "game": "Rust",
        "latest_announcement": latest,
        "checked_at": datetime.now(UTC).isoformat(),
        "expires_at": (datetime.now(UTC) + CACHE_TTL).isoformat(),
        "source": RUST_NEWS_URL,
        "stale": False,
    }


def _read_cache(*, database_path: str | Path | None = None) -> dict[str, Any] | None:
    path = Path(database_path) if database_path is not None else get_database_path()
    with _database(path) as connection:
        exists = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='upstream_intelligence_cache'"
        ).fetchone()
        if not exists:
            return None
        row = connection.execute(
            "SELECT payload_json FROM upstream_intelligence_cache WHERE cache_key=?",
            (CACHE_KEY,),
        ).fetchone()
    if row is None:
        return None
    try:
        payload = json.loads(row["payload_json"])
    except (TypeError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


def _get_cached(*, allow_stale: bool, database_path: str | Path | None = None) -> dict[str, Any] | None:
    payload = _read_cache(database_path=database_path)
    if payload is None:
        return None
    try:
        expires_at = datetime.fromisoformat(str(payload["expires_at"]))
    except (KeyError, TypeError, ValueError):
        return None
    stale = datetime.now(UTC) >= expires_at
    if stale and not allow_stale:
        return None
    return payload | {"stale": stale}


def _store_cache(payload: dict[str, Any], *, database_path: str | Path | None = None) -> None:
    path = Path(database_path) if database_path is not None else get_database_path()
    encoded = json.dumps(payload, separators=(",", ":"), ensure_ascii=False)
    with _database(path) as connection:
        connection.execute(
            """CREATE TABLE IF NOT EXISTS upstream_intelligence_cache (
                cache_key TEXT PRIMARY KEY,
                payload_json TEXT NOT NULL,
                checked_at TEXT NOT NULL,
                expires_at TEXT NOT NULL
            )"""
        )
        connection.execute(
            """INSERT INTO upstream_intelligence_cache(cache_key,payload_json,checked_at,expires_at)
               VALUES(?,?,?,?) ON CONFLICT(cache_key) DO UPDATE SET
               payload_json=excluded.payload_json,checked_at=excluded.checked_at,
               expires_at=excluded.expires_at""",
            (CACHE_KEY, encoded, payload["checked_at"], payload["expires_at"]),
        )


async def refresh_rust_release_intelligence(
    *, database_path: str | Path | None = None,
    client: httpx.AsyncClient | None = None,
) -> dict[str, Any]:
    """Fetch the official Steam/Facepunch news feed, falling back to cached data."""
    fresh = _get_cached(allow_stale=False, database_path=database_path)
    if fresh is not None:
        return fresh
    owns_client = client is None
    http = client or httpx.AsyncClient(
        timeout=REQUEST_TIMEOUT,
        trust_env=False,
        follow_redirects=False,
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
    )
    try:
        try:
            async with http.stream("GET", RUST_STEAM_NEWS_URL) as response:
                response.raise_for_status()
                content_type = response.headers.get("content-type", "").lower()
                if "json" not in content_type:
                    raise RustReleaseError("Steam returned a non-JSON Rust news response.")
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    if len(body) + len(chunk) > 2 * 1024 * 1024:
                        raise RustReleaseError("Steam's Rust news response exceeded the size limit.")
                    body.extend(chunk)
        except RustReleaseError:
            raise
        except (httpx.HTTPError, OSError) as exc:
            raise RustReleaseError("The official Rust news feed could not be reached.") from exc
        try:
            payload = json.loads(body)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise RustReleaseError("Steam returned invalid Rust news JSON.") from exc
        result = _parse_news(payload)
        _store_cache(result, database_path=database_path)
        return result
    except Exception:
        cached = _get_cached(allow_stale=True, database_path=database_path)
        if cached is not None:
            return cached
        raise
    finally:
        if owns_client:
            await http.aclose()


def format_rust_release_summary(data: dict[str, Any]) -> str:
    """Describe the latest verified announcement without fabricating a version."""
    item = data["latest_announcement"]
    published = datetime.fromisoformat(item["published_at"]).strftime("%d %B %Y")
    lines = [
        f"Latest verified Rust / Facepunch announcement: **{item['title']}** ({published}).",
        f"Official announcement: {item['url']}",
    ]
    if item.get("summary"):
        lines.append(f"Published summary: {item['summary']}")
    lines.append(
        "The official news feed does not expose a confirmed dotted game-version number; "
        "do not invent one or repeat an unverified value such as 1.17.3."
    )
    lines.append("This is release information only; no game or server update has been performed.")
    if data.get("stale"):
        lines.append("Warning: this is cached data because the live official feed could not be refreshed.")
    return "\n".join(lines)


async def build_rust_release_context(
    message: str, *, database_path: str | Path | None = None
) -> tuple[str | None, str | None]:
    """Return trusted Rust release context and strict answer rules when relevant."""
    if not is_rust_release_request(message):
        return None, None
    try:
        data = await refresh_rust_release_intelligence(database_path=database_path)
    except Exception as exc:
        logger.warning(
            "Rust release lookup unavailable (%s).",
            type(exc).__name__,
            extra={"event_code": "game_version.rust_lookup_failed"},
        )
        return None, (
            "The customer asks for current Rust version or update information, but the official "
            "Steam/Facepunch release feed is unavailable. Use current Facepunch or official Steam "
            "evidence supplied by web research in this turn if available. If no verifiable source "
            "is available, say the version/update cannot be verified. Do not guess a version number, "
            "do not claim Rust is version 1.17.3, and do not pad the answer with generic or speculative "
            "feature lists. Distinguish a published update from an upcoming scheduled update."
        )
    reference = (
        "Verified official Rust release/news metadata:\n"
        + format_rust_release_summary(data)
        + "\nSource: " + str(data["source"])
    )
    guidance = (
        "A verified official Rust/Facepunch announcement is supplied. Use its exact title, date, "
        "URL and published summary. Do not invent a dotted Rust version number: this feed does not "
        "provide one. Do not present planned/future updates as already released. If the customer "
        "specifically asks for the installed server build, explain that the announcement feed cannot "
        "verify that build and use a live server query or authorised server inspection instead. "
        "Never claim that an update was installed."
    )
    return reference, guidance
