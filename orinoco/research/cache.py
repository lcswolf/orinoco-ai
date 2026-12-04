"""Small, persistent cache for public research results.

Only a one-way digest of the query is stored. Raw user prompts and account data
are never persisted by this cache.
"""
from __future__ import annotations

import hashlib
import ipaddress
import json
import sqlite3
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse


_CACHE_SCHEMA = """
CREATE TABLE IF NOT EXISTS research_cache (
    cache_key TEXT PRIMARY KEY,
    results_json TEXT NOT NULL,
    created_at REAL NOT NULL,
    expires_at REAL NOT NULL
)
"""

_ANSWER_CACHE_SCHEMA = """
CREATE TABLE IF NOT EXISTS research_answer_cache (
    cache_key TEXT PRIMARY KEY,
    answer TEXT NOT NULL,
    created_at REAL NOT NULL,
    expires_at REAL NOT NULL
)
"""


def _cache_key(query: str, namespace: str = "query") -> str:
    """Build a namespaced digest without storing the original search query."""
    if namespace != "query":
        if not namespace.startswith("topic:") or not namespace[6:] or any(
            character not in "abcdefghijklmnopqrstuvwxyz0123456789_" for character in namespace[6:]
        ):
            raise ValueError("Invalid research cache namespace.")
        return hashlib.sha256(namespace.encode("utf-8")).hexdigest()
    import re

    ignored = {
        "a", "an", "and", "are", "as", "at", "be", "can", "could", "does", "do", "for",
        "how", "i", "in", "is", "it", "me", "of", "on", "or",
        "please", "tell", "the", "this", "to", "up", "version", "what", "when", "where", "you",
        "which", "who", "why", "with",
    }
    normalized = re.sub(
        r"\b(?:latest|current|newest|up to date|up-to-date)\b",
        "freshness",
        query.casefold()[:300],
    )
    tokens = [token.strip(".") for token in re.findall(r"[a-z0-9.]+", normalized)]
    tokens = [token for token in tokens if token]
    canonical = " ".join(sorted(set(token for token in tokens if token not in ignored)))
    if not canonical:
        canonical = " ".join(query.casefold().split())[:300]
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def get_cached_results(
    query: str,
    *,
    database_path: Path,
    now: float | None = None,
    max_age_seconds: int | None = None,
    namespace: str = "query",
) -> list[dict[str, str]] | None:
    """Return fresh, structurally valid public search results, if present."""
    if not query.strip():
        return None
    timestamp = time.time() if now is None else float(now)
    with sqlite3.connect(database_path, timeout=2.0) as connection:
        connection.execute(_CACHE_SCHEMA)
        row = connection.execute(
            "SELECT results_json, expires_at, created_at FROM research_cache WHERE cache_key = ?",
            (_cache_key(query, namespace),),
        ).fetchone()
        if row is None:
            return None
        if float(row[1]) <= timestamp or (
            max_age_seconds is not None and timestamp - float(row[2]) > max_age_seconds
        ):
            connection.execute(
                "DELETE FROM research_cache WHERE cache_key = ?",
                (_cache_key(query, namespace),),
            )
            return None
        try:
            payload = json.loads(row[0])
        except (TypeError, ValueError):
            connection.execute(
                "DELETE FROM research_cache WHERE cache_key = ?",
                (_cache_key(query, namespace),),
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
            try:
                url = urlparse(item["url"])
                hostname = url.hostname
                _ = url.port
            except ValueError:
                return None
            if (
                url.scheme not in {"http", "https"}
                or not hostname
                or url.username
                or url.password
                or hostname.lower() == "localhost"
                or hostname.lower().endswith((".localhost", ".local", ".internal", ".lan", ".home.arpa", ".test", ".example", ".invalid"))
            ):
                return None
            try:
                address = ipaddress.ip_address(hostname)
            except ValueError:
                address = None
            if address is not None and not address.is_global:
                return None
            if len(item["title"]) > 240 or len(item["url"]) > 2048 or len(item["content"]) > 700:
                return None
            result = {key: item[key] for key in required}
            published_date = item.get("published_date")
            if isinstance(published_date, str) and published_date.strip() and len(published_date) <= 80:
                result["published_date"] = published_date
            results.append(result)
        return results


def store_cached_results(
    query: str,
    results: list[dict[str, Any]],
    *,
    database_path: Path,
    ttl_seconds: int,
    now: float | None = None,
    namespace: str = "query",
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
        published_date = item.get("published_date")
        if isinstance(published_date, str) and published_date.strip():
            values["published_date"] = published_date[:80]
        if not all(isinstance(value, str) for value in values.values()):
            continue
        safe_result = {
            "title": values["title"][:240],
            "url": values["url"][:2048],
            "content": values["content"][:700],
            "engine": values["engine"][:40],
        }
        if isinstance(values.get("published_date"), str):
            safe_result["published_date"] = values["published_date"][:80]
        safe_results.append(safe_result)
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
                _cache_key(query, namespace),
                json.dumps(safe_results, ensure_ascii=False, separators=(",", ":")),
                timestamp,
                timestamp + min(int(ttl_seconds), 30 * 24 * 60 * 60),
            ),
        )
        connection.execute("DELETE FROM research_cache WHERE expires_at <= ?", (timestamp,))
        connection.execute(
            "DELETE FROM research_cache WHERE cache_key IN "
            "(SELECT cache_key FROM research_cache ORDER BY created_at DESC LIMIT -1 OFFSET 500)"
        )


def clear_expired_cache(*, database_path: Path, now: float | None = None) -> int:
    """Remove expired rows and return the number deleted."""
    timestamp = time.time() if now is None else float(now)
    with sqlite3.connect(database_path, timeout=2.0) as connection:
        connection.execute(_CACHE_SCHEMA)
        connection.execute(_ANSWER_CACHE_SCHEMA)
        research_cursor = connection.execute(
            "DELETE FROM research_cache WHERE expires_at <= ?",
            (timestamp,),
        )
        answer_cursor = connection.execute(
            "DELETE FROM research_answer_cache WHERE expires_at <= ?",
            (timestamp,),
        )
        return max(0, int(research_cursor.rowcount)) + max(0, int(answer_cursor.rowcount))


def build_answer_cache_key(
    query: str,
    *,
    system_prompt: str,
    sources: list[dict[str, str]],
    model: str,
) -> str:
    """Bind a public answer to its question, prompt/persona, evidence and model."""
    material = json.dumps(
        {
            "version": 1,
            "question": _cache_key(query, namespace),
            "system_prompt": hashlib.sha256(system_prompt.encode("utf-8")).hexdigest(),
            "sources": sources,
            "model": model,
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def get_cached_answer(
    cache_key: str,
    *,
    database_path: Path,
    now: float | None = None,
    max_age_seconds: int | None = None,
) -> str | None:
    """Return a bounded, unexpired public answer."""
    if not cache_key or len(cache_key) != 64:
        return None
    timestamp = time.time() if now is None else float(now)
    with sqlite3.connect(database_path, timeout=2.0) as connection:
        connection.execute(_ANSWER_CACHE_SCHEMA)
        row = connection.execute(
            "SELECT answer, expires_at, created_at FROM research_answer_cache WHERE cache_key = ?",
            (cache_key,),
        ).fetchone()
        if row is None:
            return None
        if (
            float(row[1]) <= timestamp
            or (max_age_seconds is not None and timestamp - float(row[2]) > max_age_seconds)
            or not isinstance(row[0], str)
            or not row[0].strip()
            or len(row[0]) > 8000
        ):
            connection.execute(
                "DELETE FROM research_answer_cache WHERE cache_key = ?",
                (cache_key,),
            )
            return None
        return row[0]


def store_cached_answer(
    cache_key: str,
    answer: str,
    *,
    database_path: Path,
    ttl_seconds: int,
    now: float | None = None,
) -> None:
    """Store only a bounded answer whose caller has established public-only context."""
    if (
        not cache_key
        or len(cache_key) != 64
        or not isinstance(answer, str)
        or not answer.strip()
        or len(answer) > 8000
        or ttl_seconds <= 0
    ):
        return
    timestamp = time.time() if now is None else float(now)
    with sqlite3.connect(database_path, timeout=2.0) as connection:
        connection.execute(_ANSWER_CACHE_SCHEMA)
        connection.execute(
            """
            INSERT INTO research_answer_cache (cache_key, answer, created_at, expires_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(cache_key) DO UPDATE SET
                answer = excluded.answer,
                created_at = excluded.created_at,
                expires_at = excluded.expires_at
            """,
            (
                cache_key,
                answer.strip(),
                timestamp,
                timestamp + min(int(ttl_seconds), 30 * 24 * 60 * 60),
            ),
        )
        connection.execute("DELETE FROM research_answer_cache WHERE expires_at <= ?", (timestamp,))
        connection.execute(
            "DELETE FROM research_answer_cache WHERE cache_key IN "
            "(SELECT cache_key FROM research_answer_cache ORDER BY created_at DESC LIMIT -1 OFFSET 500)"
        )
