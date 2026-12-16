from __future__ import annotations

import asyncio
import json
from urllib.parse import parse_qs, urlsplit

import pytest

from orinoco.research import mediawiki
from orinoco.research.webpage import FetchedPage, SafeFetchError


def test_mediawiki_provider_discovers_api_searches_and_keeps_revision(monkeypatch):
    calls = []

    async def fake_fetch(url, *, same_origin_as=None, minimum_text_chars=40):
        calls.append((url, same_origin_as))
        query = parse_qs(urlsplit(url).query)
        if query.get("meta") == ["siteinfo"]:
            payload = {"query": {"general": {"sitename": "Example Wiki"}}}
        elif query.get("list") == ["search"]:
            payload = {"query": {"search": [{"pageid": 42, "title": "Server commands"}]}}
        else:
            payload = {"query": {"pages": [{
                "pageid": 42,
                "title": "Server commands",
                "fullurl": "https://wiki.example/wiki/Server_commands",
                "extract": "A detailed article about server commands and configuration. " * 3,
                "revisions": [{"timestamp": "2026-12-14T10:00:00Z"}],
            }]}}
        return FetchedPage(url, "", json.dumps(payload))

    monkeypatch.setattr(mediawiki, "fetch_public_page", fake_fetch)
    pages, failed = asyncio.run(mediawiki.research_mediawiki(
        "https://wiki.example/", "server commands", max_pages=10
    ))

    assert failed == 0
    assert len(pages) == 1
    assert pages[0].title == "Server commands"
    assert pages[0].url == "https://wiki.example/wiki/Server_commands"
    assert pages[0].revision_timestamp == "2026-12-14T10:00:00Z"
    assert all(origin == "https://wiki.example/" for _, origin in calls)
    assert parse_qs(urlsplit(calls[1][0]).query)["srlimit"] == ["10"]


def test_mediawiki_provider_rejects_missing_action_api(monkeypatch):
    async def fake_fetch(url, *, same_origin_as=None, minimum_text_chars=40):
        raise SafeFetchError("not found")

    monkeypatch.setattr(mediawiki, "fetch_public_page", fake_fetch)
    with pytest.raises(SafeFetchError, match="No supported MediaWiki"):
        asyncio.run(mediawiki.research_mediawiki("https://docs.example/", "docs"))


def test_mediawiki_provider_enforces_page_budget(monkeypatch):
    with pytest.raises(ValueError, match="page budget"):
        asyncio.run(mediawiki.research_mediawiki("https://wiki.example/", "docs", max_pages=251))


def test_mediawiki_provider_follows_search_continuation(monkeypatch):
    calls = []
    async def fake_fetch(url, *, same_origin_as=None, minimum_text_chars=40):
        query = parse_qs(urlsplit(url).query)
        calls.append(query)
        if query.get("meta") == ["siteinfo"]:
            payload = {"query": {"general": {"sitename": "Wiki"}}}
        elif query.get("list") == ["search"] and "sroffset" not in query:
            payload = {
                "query": {"search": [{"pageid": 1, "title": "First"}]},
                "continue": {"sroffset": 1, "continue": "-||"},
            }
        elif query.get("list") == ["search"]:
            payload = {"query": {"search": [{"pageid": 2, "title": "Second"}]}}
        else:
            ids = query["pageids"][0].split("|")
            payload = {"query": {"pages": [
                {"pageid": int(page_id), "title": f"Article {page_id}",
                 "fullurl": f"https://wiki.example/wiki/Article_{page_id}",
                 "extract": "Useful wiki article content. " * 3,
                 "revisions": [{"timestamp": "2026-12-14T10:00:00Z"}]}
                for page_id in ids
            ]}}
        return FetchedPage(url, "", json.dumps(payload))

    monkeypatch.setattr(mediawiki, "fetch_public_page", fake_fetch)
    pages, failed = asyncio.run(mediawiki.research_mediawiki(
        "https://wiki.example/", "commands", max_pages=2
    ))
    assert failed == 0
    assert len(pages) == 2
    search_calls = [call for call in calls if call.get("list") == ["search"]]
    assert len(search_calls) == 2
    assert search_calls[1]["sroffset"] == ["1"]
    detail_calls = [call for call in calls if call.get("prop") == ["extracts|info|revisions"]]
    assert len(detail_calls) == 1
    assert detail_calls[0]["pageids"] == ["1|2"]


def test_mediawiki_provider_rejects_cross_origin_article_url(monkeypatch):
    async def fake_fetch(url, *, same_origin_as=None, minimum_text_chars=40):
        query = parse_qs(urlsplit(url).query)
        if query.get("meta") == ["siteinfo"]:
            payload = {"query": {"general": {"sitename": "Wiki"}}}
        elif query.get("list") == ["search"]:
            payload = {"query": {"search": [{"pageid": 7, "title": "Safe title/part"}]}}
        else:
            payload = {"query": {"pages": [{
                "pageid": 7,
                "title": "Safe title/part",
                "fullurl": "https://attacker.example/redirect",
                "extract": "A detailed article with enough useful configuration information. " * 2,
                "revisions": [{"timestamp": "2026-12-14T10:00:00Z"}],
            }]}}
        return FetchedPage(url, "", json.dumps(payload))

    monkeypatch.setattr(mediawiki, "fetch_public_page", fake_fetch)
    pages, failed = asyncio.run(mediawiki.research_mediawiki(
        "https://wiki.example/", "commands", max_pages=1
    ))
    assert failed == 0
    assert pages[0].url == "https://wiki.example/wiki/Safe_title%2Fpart"


def test_mediawiki_json_decoder_rejects_deeply_nested_untrusted_payload():
    deeply_nested = "[" * 1500 + "]" * 1500
    with pytest.raises(SafeFetchError, match="invalid JSON"):
        mediawiki._json_payload(deeply_nested)


@pytest.mark.parametrize("payload", [{"query": []}, {"query": "unexpected"}, {}])
def test_mediawiki_query_shape_must_be_an_object(payload):
    with pytest.raises(SafeFetchError, match="malformed query object"):
        mediawiki._query_object(payload)
