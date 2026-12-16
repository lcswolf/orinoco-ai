from __future__ import annotations

import asyncio
import json
import sqlite3

import httpx
import pytest

from orinoco.bedrock_version_intelligence import (
    BEDROCK_RELEASE_INDEX_URL,
    BEDROCK_SERVER_DOWNLOAD_URL,
    BEDROCK_SERVER_LINKS_URL,
    BedrockVersionError,
    _parse_article,
    _parse_release_index,
    _parse_server_package_links,
    format_bedrock_release_summary,
    get_cached_bedrock_release_intelligence,
    refresh_bedrock_release_intelligence,
)


INDEX = """
<html><body>
<a href="/hc/en-us/articles/51139845580557-Minecraft-Bedrock-Edition-26-71-Hotfix-Changelog">Minecraft: Bedrock Edition 26.71 Hotfix Changelog</a>
<a href="/hc/en-us/articles/old-Minecraft-Bedrock-Edition-26-70-Changelog">Minecraft: Bedrock Edition 26.70 Changelog</a>
<a href="/hc/en-us/articles/beta">Minecraft Preview 27.0.22</a>
</body></html>
"""
ARTICLE = """
<html><body><h1>Minecraft: Bedrock Edition 26.71 Hotfix Changelog</h1>
<p>Posted: 15 December 2026</p>
<p>A new hotfix is rolling out to address issues found in the latest update.
It will become available on each platform as it’s approved.</p></body></html>
"""
SERVER_LINKS = {
    "result": {
        "links": [
            {"downloadType": "serverBedrockWindows", "downloadUrl": "https://www.minecraft.net/bedrockdedicatedserver/bin-win/bedrock-server-1.26.71.1.zip"},
            {"downloadType": "serverBedrockLinux", "downloadUrl": "https://www.minecraft.net/bedrockdedicatedserver/bin-linux/bedrock-server-1.26.71.1.zip"},
            {"downloadType": "serverBedrockPreviewLinux", "downloadUrl": "https://www.minecraft.net/bedrockdedicatedserver/bin-linux-preview/bedrock-server-1.27.0.22.zip"},
        ]
    }
}


def test_release_index_selects_latest_bedrock_hotfix_not_preview():
    assert _parse_release_index(INDEX) == (
        "26.71",
        "hotfix",
        "https://feedback.minecraft.net/hc/en-us/articles/51139845580557-Minecraft-Bedrock-Edition-26-71-Hotfix-Changelog",
    )


def test_release_index_rejects_untrusted_or_unrecognised_links():
    with pytest.raises(BedrockVersionError):
        _parse_release_index('<a href="https://evil.example/a">Minecraft: Bedrock Edition 99.1 Changelog</a>')


def test_article_parser_rejects_version_mismatch_with_release_index():
    with pytest.raises(BedrockVersionError, match="did not match"):
        _parse_article(ARTICLE.replace("26.71", "26.70"), expected_version="26.71")


def test_article_parser_requires_expected_version_to_be_present():
    with pytest.raises(BedrockVersionError, match="did not match"):
        _parse_article("<html><body><p>Posted: 15 December 2026</p></body></html>",
                       expected_version="26.71")


def test_article_parser_extracts_publication_and_platform_rollout():
    assert _parse_article(ARTICLE) == ("15 December 2026", True)


def test_server_package_parser_accepts_stable_official_platform_links_and_excludes_preview():
    assert _parse_server_package_links(SERVER_LINKS) == {
        "windows": "1.26.71.1",
        "linux": "1.26.71.1",
    }


def test_server_package_parser_rejects_untrusted_and_preview_urls():
    payload = {"result": {"links": [
        {"downloadType": "serverBedrockLinux", "downloadUrl": "https://evil.example/bedrock-server-99.0.zip"},
        {"downloadType": "serverBedrockPreviewLinux", "downloadUrl": "https://www.minecraft.net/bedrockdedicatedserver/bin-linux-preview/bedrock-server-99.0.zip"},
    ]}}
    assert _parse_server_package_links(payload) == {}


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload
        self.headers = {"content-type": "application/json" if isinstance(payload, dict) else "text/html; charset=utf-8"}

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return None

    def raise_for_status(self):
        return None

    async def aiter_bytes(self):
        body = json.dumps(self.payload) if isinstance(self.payload, dict) else self.payload
        yield body.encode("utf-8")


class FakeClient:
    def __init__(self, responses):
        self.responses = list(responses)
        self.urls = []
        self.request_headers = []

    def stream(self, method, url, **kwargs):
        self.urls.append(url)
        self.request_headers.append(kwargs.get("headers"))
        if not self.responses:
            raise httpx.ConnectError("offline")
        return FakeResponse(self.responses.pop(0))


def test_refresh_fetches_official_sources_and_caches_separate_server_version(tmp_path):
    db = tmp_path / "orinoco.sqlite3"
    client = FakeClient([INDEX, ARTICLE, SERVER_LINKS])
    result = asyncio.run(refresh_bedrock_release_intelligence(database_path=db, client=client))
    assert result["latest_release"] == "26.71"
    assert result["release_type"] == "hotfix"
    assert result["platform_rollout_pending"] is True
    assert result["server_package_version"] == "1.26.71.1"
    assert result["server_package_versions"] == {"windows": "1.26.71.1", "linux": "1.26.71.1"}
    assert result["server_package_verified"] is True
    assert client.urls == [BEDROCK_RELEASE_INDEX_URL, result["release_url"], BEDROCK_SERVER_LINKS_URL]
    assert client.request_headers[-1] == {"Accept": "application/json"}
    cached = get_cached_bedrock_release_intelligence(database_path=db)
    assert cached["latest_release"] == "26.71"
    assert cached["server_package_version"] == "1.26.71.1"
    assert cached["stale"] is False


def test_refresh_keeps_client_release_if_server_download_page_unavailable(tmp_path):
    db = tmp_path / "orinoco.sqlite3"
    client = FakeClient([INDEX, ARTICLE])
    result = asyncio.run(refresh_bedrock_release_intelligence(database_path=db, client=client))
    assert result["latest_release"] == "26.71"
    assert result["server_package_version"] is None
    assert result["server_package_versions"] == {}
    assert result["server_package_verified"] is False


def test_refresh_uses_last_known_good_cache_when_release_index_unavailable(tmp_path):
    db = tmp_path / "orinoco.sqlite3"
    result = asyncio.run(refresh_bedrock_release_intelligence(
        database_path=db, client=FakeClient([INDEX, ARTICLE, SERVER_LINKS])
    ))
    expired_at = "2000-01-01T00:00:00+00:00"
    with sqlite3.connect(db) as connection:
        row = connection.execute(
            "SELECT payload_json FROM upstream_intelligence_cache WHERE cache_key=?",
            ("minecraft_bedrock_release_intelligence",),
        ).fetchone()
        payload = json.loads(row[0])
        payload["expires_at"] = expired_at
        connection.execute(
            "UPDATE upstream_intelligence_cache SET payload_json=?, expires_at=? WHERE cache_key=?",
            (json.dumps(payload), expired_at, "minecraft_bedrock_release_intelligence"),
        )

    class BrokenClient:
        def stream(self, method, url):
            raise httpx.ConnectError("offline")

    stale = asyncio.run(refresh_bedrock_release_intelligence(database_path=db, client=BrokenClient()))
    assert stale["latest_release"] == result["latest_release"]
    assert stale["stale"] is True


def test_summary_separates_client_and_server_and_discloses_rollout():
    answer = format_bedrock_release_summary({
        "latest_release": "26.71",
        "release_type": "hotfix",
        "published_at": "15 December 2026",
        "platform_rollout_pending": True,
        "server_package_version": None,
        "server_package_verified": False,
        "stale": True,
    })
    assert "client version: **26.71**" in answer
    assert "rolling out as each platform approves it" in answer
    assert "did not expose a verifiable" in answer
    assert "does not prove" in answer
    assert "cached data" in answer


def test_welsh_summary_keeps_server_package_distinct():
    answer = format_bedrock_release_summary({
        "latest_release": "26.71",
        "release_type": "hotfix",
        "platform_rollout_pending": True,
        "server_package_version": "1.26.71.1",
        "server_package_versions": {"linux": "1.26.71.1", "windows": "1.26.71.1"},
        "server_package_verified": True,
    }, language="cy")
    assert "Fersiwn Minecraft Bedrock diweddaraf" in answer
    assert "Pecyn Bedrock Dedicated Server swyddogol (linux): **1.26.71.1**" in answer
    assert "Nid yw fersiwn y cleient" in answer
