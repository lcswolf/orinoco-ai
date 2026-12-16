"""Read-only, official-source Minecraft Bedrock release intelligence.

Client changelogs and Bedrock Dedicated Server packages are tracked separately.
This module never downloads or installs server software.
"""
from __future__ import annotations

import json
import re
from datetime import UTC, datetime, timedelta
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx

from orinoco.db import _database, get_database_path

BEDROCK_RELEASE_INDEX_URL = "https://feedback.minecraft.net/hc/en-us/sections/360001186971-Release-Changelogs"
BEDROCK_SERVER_DOWNLOAD_URL = "https://www.minecraft.net/en-us/download/server/bedrock"
BEDROCK_SERVER_LINKS_URL = "https://net-secondary.web.minecraft-services.net/api/v1.0/download/links"
CACHE_KEY = "minecraft_bedrock_release_intelligence"
CACHE_TTL = timedelta(hours=6)
MAX_RESPONSE_BYTES = 2 * 1024 * 1024
REQUEST_TIMEOUT = httpx.Timeout(12.0, connect=5.0)
USER_AGENT = "Orinoco-AI/0.1 (https://github.com/lcswolf/orinoco-ai)"
_VERSION_TITLE = re.compile(
    r"Minecraft\s*:\s*Bedrock Edition\s+(\d+(?:\.\d+){1,3})",
    re.IGNORECASE,
)
_SERVER_ZIP = re.compile(
    r"bedrock[-_]server[-_]?([0-9]+(?:\.[0-9]+){1,3})\.zip",
    re.IGNORECASE,
)


class BedrockVersionError(RuntimeError):
    """Raised when Mojang's Bedrock release index cannot be trusted."""


class _ReleaseIndexParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.links: list[tuple[str, str]] = []
        self._href: str | None = None
        self._text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() == "a":
            self._href = dict(attrs).get("href")
            self._text = []

    def handle_data(self, data: str) -> None:
        if self._href is not None:
            self._text.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "a" and self._href is not None:
            title = " ".join(" ".join(self._text).split())
            if title and self._href:
                self.links.append((title, self._href))
            self._href = None
            self._text = []


class _PageParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.text: list[str] = []
        self.links: list[str] = []

    def handle_data(self, data: str) -> None:
        if data.strip():
            self.text.append(data.strip())

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() == "a":
            href = dict(attrs).get("href")
            if href:
                self.links.append(href)


def _now() -> datetime:
    return datetime.now(UTC)


def _parse_release_index(html: str) -> tuple[str, str, str]:
    """Return newest official stable/hotfix entry as version, type, URL."""
    parser = _ReleaseIndexParser()
    parser.feed(html)
    for title, href in parser.links:
        match = _VERSION_TITLE.search(title)
        if not match:
            continue
        lowered = title.casefold()
        if "beta" in lowered or "preview" in lowered:
            continue
        if "changelog" not in lowered:
            continue
        absolute = urljoin(BEDROCK_RELEASE_INDEX_URL, href)
        parsed = urlparse(absolute)
        if parsed.scheme != "https" or parsed.hostname != "feedback.minecraft.net":
            continue
        if "/hc/en-us/articles/" not in parsed.path:
            continue
        release_type = "hotfix" if "hotfix" in lowered else "release"
        return match.group(1), release_type, absolute
    raise BedrockVersionError("Mojang's release index did not contain a recognised Bedrock changelog.")


def _parse_article(
    html: str, *, expected_version: str | None = None
) -> tuple[str | None, bool]:
    parser = _PageParser()
    parser.feed(html)
    text = " ".join(" ".join(parser.text).split())
    article_version = _VERSION_TITLE.search(text)
    if expected_version is not None and (
        article_version is None or article_version.group(1) != expected_version
    ):
        raise BedrockVersionError(
            "The Bedrock changelog article version did not match its release-index entry."
        )
    posted = re.search(r"Posted:\s*(\d{1,2}\s+[A-Za-z]+\s+\d{4})", text, re.IGNORECASE)
    lowered = text.casefold()
    rollout_pending = "rolling out" in lowered and "approved" in lowered
    return (posted.group(1) if posted else None), rollout_pending


def _parse_server_package_links(payload: Any) -> dict[str, str]:
    """Extract stable Windows/Linux packages from Mojang's official download API."""
    if not isinstance(payload, dict):
        raise BedrockVersionError("Mojang's server download response was not an object.")
    result = payload.get("result")
    links = result.get("links") if isinstance(result, dict) else None
    if not isinstance(links, list):
        raise BedrockVersionError("Mojang's server download response had no links list.")

    versions: dict[str, str] = {}
    for item in links:
        if not isinstance(item, dict):
            continue
        download_type = item.get("downloadType")
        if download_type not in {"serverBedrockWindows", "serverBedrockLinux"}:
            continue
        download_url = item.get("downloadUrl")
        if not isinstance(download_url, str):
            continue
        parsed = urlparse(download_url)
        if parsed.scheme != "https" or parsed.hostname != "www.minecraft.net":
            continue
        if parsed.path.startswith("/bedrockdedicatedserver/bin-win/") and download_type == "serverBedrockWindows":
            platform = "windows"
        elif parsed.path.startswith("/bedrockdedicatedserver/bin-linux/") and download_type == "serverBedrockLinux":
            platform = "linux"
        else:
            continue
        match = _SERVER_ZIP.search(parsed.path)
        if match:
            versions[platform] = match.group(1)
    return versions


async def _get_html(client: httpx.AsyncClient, url: str) -> str:
    try:
        async with client.stream("GET", url) as response:
            response.raise_for_status()
            content_type = response.headers.get("content-type", "").lower()
            if "html" not in content_type and "text/" not in content_type:
                raise BedrockVersionError("A Minecraft release page returned a non-HTML response.")
            body = bytearray()
            async for chunk in response.aiter_bytes():
                if len(body) + len(chunk) > MAX_RESPONSE_BYTES:
                    raise BedrockVersionError("A Minecraft release page exceeded the size limit.")
                body.extend(chunk)
    except BedrockVersionError:
        raise
    except (httpx.HTTPError, OSError) as exc:
        raise BedrockVersionError("A Minecraft release page could not be reached.") from exc
    try:
        return body.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise BedrockVersionError("A Minecraft release page was not valid UTF-8.") from exc


async def _get_json(client: httpx.AsyncClient, url: str) -> Any:
    try:
        async with client.stream("GET", url, headers={"Accept": "application/json"}) as response:
            response.raise_for_status()
            content_type = response.headers.get("content-type", "").lower()
            if "json" not in content_type:
                raise BedrockVersionError("Mojang's server download API returned a non-JSON response.")
            body = bytearray()
            async for chunk in response.aiter_bytes():
                if len(body) + len(chunk) > MAX_RESPONSE_BYTES:
                    raise BedrockVersionError("Mojang's server download response exceeded the size limit.")
                body.extend(chunk)
    except BedrockVersionError:
        raise
    except (httpx.HTTPError, OSError) as exc:
        raise BedrockVersionError("Mojang's server download API could not be reached.") from exc
    try:
        return json.loads(body)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise BedrockVersionError("Mojang's server download response was not valid JSON.") from exc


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


def get_cached_bedrock_release_intelligence(
    *, allow_stale: bool = True, database_path: str | Path | None = None
) -> dict[str, Any] | None:
    payload = _read_cache(database_path=database_path)
    if payload is None:
        return None
    try:
        expires_at = datetime.fromisoformat(str(payload["expires_at"]))
    except (KeyError, TypeError, ValueError):
        return None
    stale = _now() >= expires_at
    if stale and not allow_stale:
        return None
    return payload | {"stale": stale}


async def refresh_bedrock_release_intelligence(
    *,
    database_path: str | Path | None = None,
    client: httpx.AsyncClient | None = None,
) -> dict[str, Any]:
    """Refresh official Bedrock changelog and separately inspect stable BDS packages."""
    fresh_cache = get_cached_bedrock_release_intelligence(
        allow_stale=False, database_path=database_path
    )
    if fresh_cache is not None:
        return fresh_cache

    owns_client = client is None
    http = client or httpx.AsyncClient(
        timeout=REQUEST_TIMEOUT,
        trust_env=False,
        follow_redirects=False,
        headers={"User-Agent": USER_AGENT, "Accept": "text/html"},
    )
    try:
        index_html = await _get_html(http, BEDROCK_RELEASE_INDEX_URL)
        release, release_type, article_url = _parse_release_index(index_html)
        article_html = await _get_html(http, article_url)
        published_at, rollout_pending = _parse_article(article_html, expected_version=release)

        # Mojang's download-links API provides stable Windows/Linux packages
        # separately from Preview. Never infer BDS from the client changelog.
        server_package_versions: dict[str, str] = {}
        try:
            server_payload = await _get_json(http, BEDROCK_SERVER_LINKS_URL)
            server_package_versions = _parse_server_package_links(server_payload)
        except BedrockVersionError:
            pass
        server_package_version = (
            next(iter(server_package_versions.values()))
            if len(server_package_versions) == 2 and len(set(server_package_versions.values())) == 1
            else None
        )
        server_package_verified = len(server_package_versions) == 2

        checked = _now()
        result = {
            "game": "Minecraft",
            "edition": "Bedrock",
            "latest_release": release,
            "release_type": release_type,
            "published_at": published_at,
            "platform_rollout_pending": rollout_pending,
            "release_index_url": BEDROCK_RELEASE_INDEX_URL,
            "release_url": article_url,
            "server_package_version": server_package_version,
            "server_package_versions": server_package_versions,
            "server_package_verified": server_package_verified,
            "server_download_page": BEDROCK_SERVER_DOWNLOAD_URL,
            "server_links_api": BEDROCK_SERVER_LINKS_URL,
            "checked_at": checked.isoformat(),
            "expires_at": (checked + CACHE_TTL).isoformat(),
            "sources": (
                BEDROCK_RELEASE_INDEX_URL,
                article_url,
                BEDROCK_SERVER_DOWNLOAD_URL,
                BEDROCK_SERVER_LINKS_URL,
            ),
            "stale": False,
        }
        _store_cache(result, database_path=database_path)
        return result
    except Exception:
        cached = get_cached_bedrock_release_intelligence(
            allow_stale=True, database_path=database_path
        )
        if cached is not None:
            return cached
        raise
    finally:
        if owns_client:
            await http.aclose()


def format_bedrock_release_summary(data: dict[str, Any], *, language: str = "en") -> str:
    """Render client and dedicated-server information without conflating versions."""
    release = str(data.get("latest_release") or "unknown")
    kind = str(data.get("release_type") or "release")
    published = data.get("published_at")
    stale = bool(data.get("stale"))
    rollout_pending = bool(data.get("platform_rollout_pending"))
    server_version = data.get("server_package_version")
    server_verified = bool(data.get("server_package_verified"))

    if language == "cy":
        kind_label = "hotfix" if kind == "hotfix" else "rhyddhad sefydlog"
        lines = [f"Fersiwn Minecraft Bedrock diweddaraf a gyhoeddwyd: **{release}** ({kind_label})."]
        if published:
            lines.append(f"Dyddiad cyhoeddi: {published}.")
        if rollout_pending:
            lines.append("Mae'r hotfix yn cael ei gyflwyno fesul platfform wrth i gymeradwyaeth gyrraedd.")
        server_versions = data.get("server_package_versions") or {}
        if server_versions:
            for platform, version in sorted(server_versions.items()):
                lines.append(f"Pecyn Bedrock Dedicated Server swyddogol ({platform}): **{version}**.")
        elif server_verified and server_version:
            lines.append(f"Pecyn Bedrock Dedicated Server swyddogol: **{server_version}**.")
        else:
            lines.append("Ni ellir cadarnhau fersiwn pecyn Bedrock Dedicated Server o API lawrlwytho swyddogol Mojang ar hyn o bryd.")
        lines.append("Nid yw fersiwn y cleient yn profi bod pecyn y gweinydd yr un fersiwn. Ni chafodd unrhyw weinydd ei ddiweddaru.")
        if stale:
            lines.append("Rhybudd: data wedi'i storio; ni lwyddodd y gwiriad byw.")
        return "\n".join(lines)

    kind_label = "hotfix" if kind == "hotfix" else "stable release"
    lines = [f"Latest published Minecraft Bedrock client version: **{release}** ({kind_label})."]
    if published:
        lines.append(f"Published: {published}.")
    if rollout_pending:
        lines.append("The hotfix is rolling out as each platform approves it; availability may vary by platform.")
    server_versions = data.get("server_package_versions") or {}
    if server_versions:
        for platform, version in sorted(server_versions.items()):
            lines.append(f"Official Bedrock Dedicated Server package ({platform}): **{version}**.")
    elif server_verified and server_version:
        lines.append(f"Official Bedrock Dedicated Server package: **{server_version}**.")
    else:
        lines.append("Mojang's official download API did not expose a verifiable Bedrock Dedicated Server package version.")
    lines.append("The client version does not prove the dedicated-server package has the same version. No server update has been performed.")
    if stale:
        lines.append("Warning: showing cached data because the live check did not succeed.")
    return "\n".join(lines)
