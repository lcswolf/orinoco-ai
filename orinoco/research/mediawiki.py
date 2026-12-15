"""Bounded, read-only research provider for MediaWiki installations.

The provider discovers the Action API on the configured origin, searches article
titles and fetches plain-text extracts with revision timestamps. All HTTP traffic
uses the shared DNS-pinned public fetcher; API results are untrusted reference data.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from urllib.parse import urlencode, urlsplit, urlunsplit

from orinoco.research.webpage import SafeFetchError, fetch_public_page


@dataclass(frozen=True)
class MediaWikiPage:
    url: str
    title: str
    text: str
    revision_timestamp: str | None = None


def _api_url(origin_url: str, path: str) -> str:
    parsed = urlsplit(origin_url)
    return urlunsplit((parsed.scheme, parsed.netloc, path, "", ""))


def _query_url(api_url: str, params: dict[str, str]) -> str:
    return api_url + "?" + urlencode(params)


def _json_payload(raw: str) -> dict:
    try:
        value = json.loads(raw)
    except (TypeError, ValueError) as exc:
        raise SafeFetchError("The MediaWiki API returned invalid JSON.") from exc
    if not isinstance(value, dict) or value.get("error"):
        raise SafeFetchError("The MediaWiki API returned an error response.")
    return value


async def research_mediawiki(
    root_url: str,
    query: str,
    *,
    max_pages: int = 100,
) -> tuple[list[MediaWikiPage], int]:
    """Discover and query a same-origin MediaWiki Action API within a hard page cap."""
    if not 1 <= max_pages <= 250:
        raise ValueError("MediaWiki page budget must be between 1 and 250.")
    parsed = urlsplit(root_url)
    origin = urlunsplit((parsed.scheme, parsed.netloc, "/", "", ""))
    candidates = (
        _api_url(origin, "/w/api.php"),
        _api_url(origin, "/api.php"),
    )
    api_url = None
    for candidate in candidates:
        try:
            response = await fetch_public_page(
                _query_url(candidate, {
                    "action": "query",
                    "meta": "siteinfo",
                    "siprop": "general",
                    "format": "json",
                    "formatversion": "2",
                }),
                same_origin_as=origin,
                minimum_text_chars=2,
            )
            payload = _json_payload(response.text)
            general = payload.get("query", {}).get("general", {})
            if isinstance(general, dict) and general.get("sitename"):
                api_url = candidate
                break
        except SafeFetchError:
            continue
    if api_url is None:
        raise SafeFetchError("No supported MediaWiki Action API was found on this website.")

    search_response = await fetch_public_page(
        _query_url(api_url, {
            "action": "query",
            "list": "search",
            "srsearch": query[:240],
            "srnamespace": "0",
            "srlimit": str(min(max_pages, 50)),
            "format": "json",
            "formatversion": "2",
        }),
        same_origin_as=origin,
        minimum_text_chars=2,
    )
    search_payload = _json_payload(search_response.text)
    search_items = search_payload.get("query", {}).get("search", [])
    if not isinstance(search_items, list):
        raise SafeFetchError("The MediaWiki search response was malformed.")

    pages: list[MediaWikiPage] = []
    failed = 0
    seen: set[int] = set()
    for item in search_items[:max_pages]:
        if not isinstance(item, dict):
            failed += 1
            continue
        page_id = item.get("pageid")
        title = str(item.get("title") or "")[:240]
        if not isinstance(page_id, int) or page_id in seen or not title:
            failed += 1
            continue
        seen.add(page_id)
        detail_response = await fetch_public_page(
            _query_url(api_url, {
                "action": "query",
                "prop": "extracts|info|revisions",
                "pageids": str(page_id),
                "explaintext": "1",
                "exsectionformat": "plain",
                "inprop": "url",
                "rvprop": "timestamp",
                "rvslots": "main",
                "format": "json",
                "formatversion": "2",
            }),
            same_origin_as=origin,
            minimum_text_chars=2,
        )
        detail_payload = _json_payload(detail_response.text)
        detail_items = detail_payload.get("query", {}).get("pages", [])
        if not isinstance(detail_items, list) or not detail_items:
            failed += 1
            continue
        detail = detail_items[0]
        extract = detail.get("extract", "") if isinstance(detail, dict) else ""
        if not isinstance(extract, str) or len(extract.strip()) < 40:
            failed += 1
            continue
        revisions = detail.get("revisions", [])
        revision_timestamp = None
        if isinstance(revisions, list) and revisions and isinstance(revisions[0], dict):
            value = revisions[0].get("timestamp")
            revision_timestamp = value if isinstance(value, str) else None
        article_url = detail.get("fullurl") if isinstance(detail, dict) else None
        if not isinstance(article_url, str) or urlsplit(article_url).netloc != parsed.netloc:
            article_url = origin.rstrip("/") + "/wiki/" + title.replace(" ", "_")
        pages.append(MediaWikiPage(
            url=article_url,
            title=str(detail.get("title") or title)[:240],
            text=extract[:16000],
            revision_timestamp=revision_timestamp,
        ))
    return pages, failed
