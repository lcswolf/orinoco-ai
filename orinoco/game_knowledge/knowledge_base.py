"""Local, approved support knowledge for deterministic FAQ responses.

Only exact, administrator-approved question variants are returned directly.
The admin API must authenticate and authorise editors before calling upsert_entry.
"""
from __future__ import annotations

import re
import sqlite3
from contextlib import closing
import time
import unicodedata
from pathlib import Path
from urllib.parse import urlparse

_MAX_ENTRIES = 1000
_MAX_VARIANTS = 20
_MAX_ANSWER = 6000
_SCHEMA = """
CREATE TABLE IF NOT EXISTS support_knowledge_entries (
    entry_id TEXT PRIMARY KEY,
    category TEXT NOT NULL,
    language TEXT NOT NULL,
    answer TEXT NOT NULL,
    source_url TEXT NOT NULL,
    source_title TEXT NOT NULL,
    approved INTEGER NOT NULL CHECK (approved IN (0, 1)),
    enabled INTEGER NOT NULL CHECK (enabled IN (0, 1)),
    expires_at REAL,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS support_knowledge_variants (
    normalized_question TEXT PRIMARY KEY,
    entry_id TEXT NOT NULL REFERENCES support_knowledge_entries(entry_id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_support_knowledge_entry
ON support_knowledge_variants(entry_id);
"""


def normalize_question(value: str) -> str:
    """Normalise a question consistently while preserving Welsh letters."""
    if not isinstance(value, str):
        return ""
    value = unicodedata.normalize("NFKC", value).casefold()
    return " ".join("".join(ch if ch.isalnum() else " " for ch in value).split())[:300]


def _database(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(path, timeout=2.0)
    connection.execute("PRAGMA foreign_keys = ON")
    connection.executescript(_SCHEMA)
    return connection


def upsert_entry(
    entry_id: str,
    *,
    question_variants: list[str],
    answer: str,
    category: str,
    language: str,
    source_url: str,
    source_title: str = "",
    approved: bool = False,
    enabled: bool = True,
    ttl_seconds: int | None = None,
    database_path: Path,
    now: float | None = None,
) -> None:
    """Create/update one bounded entry; callers must enforce administrator access."""
    if not isinstance(entry_id, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,79}", entry_id):
        raise ValueError("Invalid knowledge entry identifier.")
    if not isinstance(question_variants, list) or not 1 <= len(question_variants) <= _MAX_VARIANTS:
        raise ValueError("A knowledge entry needs between 1 and 20 question variants.")
    variants = list(dict.fromkeys(normalize_question(item) for item in question_variants))
    if any(not item or len(item) > 300 for item in variants):
        raise ValueError("A question variant is empty or too long.")
    if not isinstance(answer, str) or not answer.strip() or len(answer) > _MAX_ANSWER:
        raise ValueError("Knowledge answers must contain 1 to 6000 characters.")
    if not isinstance(category, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_.-]{0,39}", category):
        raise ValueError("Invalid knowledge category.")
    if language not in {"en", "cy", "both"}:
        raise ValueError("Knowledge language must be en, cy or both.")
    parsed = urlparse(source_url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("Knowledge sources must use a valid HTTPS URL.")
    if not isinstance(approved, bool) or not isinstance(enabled, bool):
        raise ValueError("Approval and enabled flags must be boolean.")
    if ttl_seconds is not None and (
        isinstance(ttl_seconds, bool) or not isinstance(ttl_seconds, int)
        or not 60 <= ttl_seconds <= 365 * 24 * 60 * 60
    ):
        raise ValueError("Knowledge expiry must be between 60 seconds and one year.")
    timestamp = time.time() if now is None else float(now)
    expires_at = timestamp + ttl_seconds if ttl_seconds is not None else None
    with closing(_database(database_path)) as connection, connection:
        connection.execute(
            """INSERT INTO support_knowledge_entries
            (entry_id, category, language, answer, source_url, source_title,
             approved, enabled, expires_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(entry_id) DO UPDATE SET
              category=excluded.category, language=excluded.language,
              answer=excluded.answer, source_url=excluded.source_url,
              source_title=excluded.source_title, approved=excluded.approved,
              enabled=excluded.enabled, expires_at=excluded.expires_at,
              updated_at=excluded.updated_at""",
            (entry_id, category, language, answer.strip(), source_url[:2048],
             source_title[:200], int(approved), int(enabled), expires_at, timestamp),
        )
        connection.execute(
            "DELETE FROM support_knowledge_variants WHERE entry_id = ?", (entry_id,)
        )
        connection.executemany(
            "INSERT INTO support_knowledge_variants(normalized_question, entry_id) VALUES (?, ?)",
            [(variant, entry_id) for variant in variants],
        )
        # Bound the shared knowledge store. Oldest entries are pruned only when
        # capacity is exceeded; active approved entries are not silently evicted.
        count = int(connection.execute("SELECT COUNT(*) FROM support_knowledge_entries").fetchone()[0])
        if count > _MAX_ENTRIES:
            raise ValueError("Support knowledge capacity reached; remove an entry before adding another.")


def lookup_approved_answer(
    question: str,
    *,
    language: str = "en",
    database_path: Path,
    now: float | None = None,
) -> str | None:
    """Return an exact approved answer; uncertain matches deliberately fall through."""
    normalized = normalize_question(question)
    if not normalized or language not in {"en", "cy"}:
        return None
    timestamp = time.time() if now is None else float(now)
    try:
        with _database(database_path) as connection:
            row = connection.execute(
                """SELECT e.answer, e.source_url, e.language, e.expires_at
                FROM support_knowledge_variants v
                JOIN support_knowledge_entries e ON e.entry_id = v.entry_id
                WHERE v.normalized_question = ?
                  AND e.approved = 1 AND e.enabled = 1
                  AND (e.expires_at IS NULL OR e.expires_at > ?)
                  AND e.language IN (?, 'both')
                LIMIT 1""",
                (normalized, timestamp, language),
            ).fetchone()
    except sqlite3.Error:
        # Knowledge storage is an optimisation, never a dependency for chat.
        return None
    if row is None:
        return None
    answer, source_url, _entry_language, _expires_at = row
    if not isinstance(answer, str) or not answer.strip() or len(answer) > _MAX_ANSWER:
        return None
    source_line = f"\n\nSource: {source_url}"
    if source_url and source_url not in answer:
        return answer + source_line
    return answer
