"""Small, persistent cache for public research results.

Only a one-way digest of the query is stored. Raw user prompts and account data
are never persisted by this cache.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
import ipaddress


_CACHE_SCHEMA = """
CREATE TABLE IF NOT EXISTS research_cache (
    cache_key TEXT PRIMARY KEY,
    results_json TEXT NOT NULL,
    created_at REAL NOT NULL,
    expires_at REAL NOT NULL
)
"""


def _cache_key(query: str) -> str:
    """Build a phrase-tolerant key without storing the original search query."""
    import re

    ignored = {
        "a", "an", "and", "are", "as", "at", "be", "does", "do", "for",
        "how", "i", "in", "is", "it", "me", "of", "on", "or",
        "please", "the", "this", "to", "up", "what", "when", "where",
        "which", "who", "why", "with",
    }
    normalized = re.sub(
        r"\b(?:latest|current|newest|up to date|up-to-date)\b",
        "freshness",
        query.casefold()[:300],
    )
    tokens = re.findall(r"[a-z0-9]+(?:\.[a-z0-9]+){0,4}", normalized)
    canonical = " ".join(sorted(set(token for token in tokens if token not in ignored)))
    if not canonical:
        canonical = " ".join(query.casefold().split())[:300]
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def get_cached_results(
    query: str,
    *,
    database_path: Path,
    now: float | None = None,
) -> list[dict[str, str]] | None:
    """Return fresh, structurally valid public search results, if present."""
    if not query.strip():
        return None
    timestamp = time.time() if now is None else float(now)
    with sqlite3.connect(database_path, timeout=2.0) as connection:
        connection.execute(_CACHE_SCHEMA)
        row = connection.execute(
            "SELECT results_json, expires_at FROM research_cache WHERE cache_key = ?",
            (_cache_key(query),),
        ).fetchone()
        if row is None:
            return None
        if float(row[1]) <= timestamp:
            connection.execute(
                "DELETE FROM research_cache WHERE cache_key = ?",
                (_cache_key(query),),
            )
            return None
        try:
            payload = json.loads(row[0])
        except (TypeError, ValueError):
            connection.execute(
                "DELETE FROM research_cache WHERE cache_key = ?",
                (_cache_key(query),),
            )
            return None
        if not isinstance(payload, list) or len(payload) > 8:
            return None
        results: list[dict[str, str]] = []
        required = {"title", "url", "content", "engine"}
        for item in payload:
            if not isinstance(item, dict) or not required.issubset(item):
                return None
            if any(not isinstance(item[key], str) for key in required):
                return None
            url = urlparse(item["url"])
            if url.scheme not in {"http", "https"} or not url.hostname or url.username or url.password:
                return None
            try:
                address = ipaddress.ip_address(url.hostname)
            except ValueError:
                address = None
            if address is not None and not address.is_global:
                return None
            if len(item["title"]) > 240 or len(item["url"]) > 2048 or len(item["content"]) > 700:
                return None
            results.append({key: item[key] for key in required})
        return results


def store_cached_results(
    query: str,
    results: list[dict[str, Any]],
    *,
    database_path: Path,
    ttl_seconds: int,
    now: float | None = None,
) -> None:
    """Store bounded public search evidence without retaining its query text."""
    if not query.strip() or not results or ttl_seconds <= 0:
        return
    safe_results: list[dict[str, str]] = []
    for item in results[:8]:
        if not isinstance(item, dict):
            continue
        values = {
            "title": item.get("title"),
            "url": item.get("url"),
            "content": item.get("content"),
            "engine": item.get("engine", "SearXNG"),
        }
        if not all(isinstance(value, str) for value in values.values()):
            continue
        safe_results.append({
            "title": values["title"][:240],
            "url": values["url"][:2048],
            "content": values["content"][:700],
            "engine": values["engine"][:40],
        })
    if not safe_results:
        return
    timestamp = time.time() if now is None else float(now)
    with sqlite3.connect(database_path, timeout=2.0) as connection:
        connection.execute(_CACHE_SCHEMA)
        connection.execute(
            """
            INSERT INTO research_cache (cache_key, results_json, created_at, expires_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(cache_key) DO UPDATE SET
                results_json = excluded.results_json,
                created_at = excluded.created_at,
                expires_at = excluded.expires_at
            """,
            (
                _cache_key(query),
                json.dumps(safe_results, ensure_ascii=False, separators=(",", ":")),
                timestamp,
                timestamp + min(int(ttl_seconds), 30 * 24 * 60 * 60),
            ),
        )


def clear_expired_cache(*, database_path: Path, now: float | None = None) -> int:
    """Remove expired rows and return the number deleted."""
    timestamp = time.time() if now is None else float(now)
    with sqlite3.connect(database_path, timeout=2.0) as connection:
        connection.execute(_CACHE_SCHEMA)
        cursor = connection.execute(
            "DELETE FROM research_cache WHERE expires_at <= ?",
            (timestamp,),
        )
        return max(0, int(cursor.rowcount))
