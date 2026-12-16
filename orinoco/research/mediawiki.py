"""Bounded, read-only research provider for MediaWiki installations."""
from __future__ import annotations

import json
from dataclasses import dataclass
from urllib.parse import quote, urlencode, urlsplit, urlunsplit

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


def _validate_json_nesting(raw: str, *, maximum_depth: int = 100) -> None:
    """Reject excessively nested JSON before the standard decoder allocates it."""
    depth = 0
    in_string = False
    escaped = False
    for character in raw:
        if in_string:
            if escaped:
                escaped = False
            elif character == "\\":
                escaped = True
            elif character == '"':
                in_string = False
            continue
        if character == '"':
            in_string = True
        elif character in "[{":
            depth += 1
            if depth > maximum_depth:
                raise SafeFetchError("The MediaWiki API returned invalid JSON (nesting limit exceeded).")
        elif character in "]}":
            depth = max(0, depth - 1)


def _json_payload(raw: str) -> dict:
    if not isinstance(raw, str):
        raise SafeFetchError("The MediaWiki API returned invalid JSON.")
    _validate_json_nesting(raw)
    try:
        value = json.loads(raw)
    except (TypeError, ValueError, RecursionError):
        raise SafeFetchError("The MediaWiki API returned invalid JSON.") from None
    if not isinstance(value, dict) or value.get("error"):
        raise SafeFetchError("The MediaWiki API returned an error response.")
    return value


def _query_object(payload: dict) -> dict:
    query = payload.get("query")
    if not isinstance(query, dict):
        raise SafeFetchError("The MediaWiki API returned a malformed query object.")
    return query


async def research_mediawiki(
    root_url: str,
    query: str,
    *,
    max_pages: int = 100,
) -> tuple[list[MediaWikiPage], int]:
    """Search and fetch MediaWiki articles, following API continuation within a hard cap."""
    if not 1 <= max_pages <= 250:
        raise ValueError("MediaWiki page budget must be between 1 and 250.")
    parsed = urlsplit(root_url)
    origin = urlunsplit((parsed.scheme, parsed.netloc, "/", "", ""))
    candidates = (_api_url(origin, "/w/api.php"), _api_url(origin, "/api.php"))
    api_url = None
    for candidate in candidates:
        try:
            response = await fetch_public_page(
                _query_url(candidate, {
                    "action": "query", "meta": "siteinfo", "siprop": "general",
                    "format": "json", "formatversion": "2",
                }),
                same_origin_as=origin, minimum_text_chars=2,
            )
            payload = _json_payload(response.text)
            general = _query_object(payload).get("general")
            if isinstance(general, dict) and general.get("sitename"):
                api_url = candidate
                break
        except SafeFetchError:
            continue
    if api_url is None:
        raise SafeFetchError("No supported MediaWiki Action API was found on this website.")

    page_ids: list[int] = []
    titles: dict[int, str] = {}
    continuation: dict[str, str] = {}
    seen_continuations: set[tuple[tuple[str, str], ...]] = set()
    failed = 0
    # MediaWiki returns at most 50 search results per request. Follow its opaque
    # continuation tokens, but never exceed the administrator's total page budget.
    while len(page_ids) < max_pages:
        params = {
            "action": "query", "list": "search", "srsearch": query[:240],
            "srnamespace": "0", "srlimit": str(min(max_pages - len(page_ids), 50)),
            "format": "json", "formatversion": "2",
        }
        params.update(continuation)
        response = await fetch_public_page(
            _query_url(api_url, params), same_origin_as=origin, minimum_text_chars=2
        )
        payload = _json_payload(response.text)
        items = _query_object(payload).get("search")
        if not isinstance(items, list):
            raise SafeFetchError("The MediaWiki search response was malformed.")
        for item in items:
            if not isinstance(item, dict) or not isinstance(item.get("pageid"), int):
                failed += 1
                continue
            page_id = item["pageid"]
            if page_id not in titles:
                page_ids.append(page_id)
                titles[page_id] = str(item.get("title") or "")[:240]
                if len(page_ids) >= max_pages:
                    break
        next_values = payload.get("continue")
        if not isinstance(next_values, dict) or not next_values:
            break
        # Only scalar continuation values are accepted and encoded as query data.
        continuation = {
            str(key): str(value)[:512]
            for key, value in next_values.items()
            if isinstance(key, str) and isinstance(value, (str, int))
        }
        marker = tuple(sorted(continuation.items()))
        if not continuation or marker in seen_continuations:
            break
        seen_continuations.add(marker)

    pages: list[MediaWikiPage] = []
    # Fetch article details in bounded batches to reduce API traffic on large wikis.
    for offset in range(0, len(page_ids), 50):
        batch = page_ids[offset:offset + 50]
        try:
            response = await fetch_public_page(
                _query_url(api_url, {
                    "action": "query", "prop": "extracts|info|revisions",
                    "pageids": "|".join(str(page_id) for page_id in batch),
                    "explaintext": "1", "exsectionformat": "plain", "inprop": "url",
                    "rvprop": "timestamp", "rvslots": "main",
                    "format": "json", "formatversion": "2",
                }),
                same_origin_as=origin, minimum_text_chars=2,
            )
            payload = _json_payload(response.text)
        except SafeFetchError:
            failed += len(batch)
            continue
        details = _query_object(payload).get("pages")
        if not isinstance(details, list):
            failed += len(batch)
            continue
        found: set[int] = set()
        for detail in details:
            if not isinstance(detail, dict) or not isinstance(detail.get("pageid"), int):
                failed += 1
                continue
            page_id = detail["pageid"]
            found.add(page_id)
            extract = detail.get("extract", "")
            if not isinstance(extract, str) or len(extract.strip()) < 40:
                failed += 1
                continue
            revisions = detail.get("revisions", [])
            revision_timestamp = None
            if isinstance(revisions, list) and revisions and isinstance(revisions[0], dict):
                value = revisions[0].get("timestamp")
                revision_timestamp = value if isinstance(value, str) else None
            article_url = detail.get("fullurl")
            valid_article_url = False
            if isinstance(article_url, str):
                try:
                    article = urlsplit(article_url)
                    valid_article_url = (
                        not article.username and not article.password
                        and article.scheme == parsed.scheme
                        and article.hostname == parsed.hostname
                        and (article.port or (443 if article.scheme == "https" else 80))
                        == (parsed.port or (443 if parsed.scheme == "https" else 80))
                    )
                except ValueError:
                    valid_article_url = False
            if not valid_article_url:
                title = str(detail.get("title") or titles.get(page_id, ""))
                article_url = origin.rstrip("/") + "/wiki/" + quote(title.replace(" ", "_"), safe="")
            pages.append(MediaWikiPage(
                url=article_url,
                title=str(detail.get("title") or titles.get(page_id, ""))[:240],
                text=extract[:16000],
                revision_timestamp=revision_timestamp,
            ))
        failed += len(set(batch) - found)
    return pages[:max_pages], failed
