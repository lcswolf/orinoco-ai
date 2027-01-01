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
    freshness_class TEXT NOT NULL DEFAULT 'static',
    ttl_seconds INTEGER,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS support_knowledge_variants (
    normalized_question TEXT PRIMARY KEY,
    entry_id TEXT NOT NULL REFERENCES support_knowledge_entries(entry_id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_support_knowledge_entry
ON support_knowledge_variants(entry_id);
CREATE TABLE IF NOT EXISTS support_knowledge_metrics (
    metric_key TEXT PRIMARY KEY CHECK (metric_key IN ('exact_hit', 'lexical_hit', 'context_hit', 'miss')),
    count INTEGER NOT NULL DEFAULT 0 CHECK (count >= 0),
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS support_knowledge_verifications (
    entry_id TEXT PRIMARY KEY REFERENCES support_knowledge_entries(entry_id) ON DELETE CASCADE,
    verified_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS support_knowledge_fast_path_timing (
    metric_key TEXT PRIMARY KEY CHECK (metric_key = 'direct_lookup'),
    sample_count INTEGER NOT NULL DEFAULT 0 CHECK (sample_count >= 0),
    total_duration_ms REAL NOT NULL DEFAULT 0 CHECK (total_duration_ms >= 0),
    max_duration_ms REAL NOT NULL DEFAULT 0 CHECK (max_duration_ms >= 0),
    updated_at REAL NOT NULL
);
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
    entry_columns = {row[1] for row in connection.execute("PRAGMA table_info(support_knowledge_entries)")}
    if "freshness_class" not in entry_columns:
        connection.execute("ALTER TABLE support_knowledge_entries ADD COLUMN freshness_class TEXT NOT NULL DEFAULT 'static'")
    if "ttl_seconds" not in entry_columns:
        connection.execute("ALTER TABLE support_knowledge_entries ADD COLUMN ttl_seconds INTEGER")
    metric_schema = connection.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'support_knowledge_metrics'"
    ).fetchone()
    if metric_schema and "context_hit" not in str(metric_schema[0]):
        # Preserve existing aggregate counters while adding the context-only category.
        try:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                """CREATE TABLE support_knowledge_metrics_new (
                    metric_key TEXT PRIMARY KEY CHECK (
                        metric_key IN ('exact_hit', 'lexical_hit', 'context_hit', 'miss')
                    ),
                    count INTEGER NOT NULL DEFAULT 0 CHECK (count >= 0),
                    updated_at REAL NOT NULL
                )"""
            )
            connection.execute(
                """INSERT INTO support_knowledge_metrics_new(metric_key, count, updated_at)
                SELECT metric_key, count, updated_at FROM support_knowledge_metrics"""
            )
            connection.execute("DROP TABLE support_knowledge_metrics")
            connection.execute(
                "ALTER TABLE support_knowledge_metrics_new RENAME TO support_knowledge_metrics"
            )
            connection.commit()
        except sqlite3.Error:
            connection.rollback()
            connection.close()
            raise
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
    clear_expiry: bool = False,
    freshness_class: str | None = None,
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
    if not isinstance(clear_expiry, bool):
        raise ValueError("clear_expiry must be boolean.")
    if freshness_class is not None and (not isinstance(freshness_class, str) or freshness_class not in {"static", "volatile"}):
        raise ValueError("Knowledge freshness must be static or volatile.")
    if clear_expiry and ttl_seconds is not None:
        raise ValueError("Choose a new expiry or explicitly remove expiry, not both.")
    if ttl_seconds is not None and (
        isinstance(ttl_seconds, bool) or not isinstance(ttl_seconds, int)
        or not 60 <= ttl_seconds <= 365 * 24 * 60 * 60
    ):
        raise ValueError("Knowledge expiry must be between 60 seconds and one year.")
    timestamp = time.time() if now is None else float(now)
    with closing(_database(database_path)) as connection, connection:
        existing = connection.execute(
            """SELECT category, language, answer, source_url, source_title,
                      approved, enabled, expires_at, freshness_class, ttl_seconds
               FROM support_knowledge_entries WHERE entry_id = ?""",
            (entry_id,),
        ).fetchone()
        existing_variants = (
            {
                str(row[0]) for row in connection.execute(
                    "SELECT normalized_question FROM support_knowledge_variants WHERE entry_id = ?",
                    (entry_id,),
                ).fetchall()
            }
            if existing is not None else set()
        )
        content_changed = existing is not None and (
            existing[0] != category
            or existing[1] != language
            or existing[2] != answer.strip()
            or existing[3] != source_url[:2048]
            or existing[4] != source_title[:200]
            or (freshness_class is not None and existing[8] != freshness_class)
            or existing_variants != set(variants)
        )
        # A content/provenance edit must return a published entry to review.
        # A no-op save preserves the current approval; new entries may be
        # approved at creation, but existing entries require explicit reapproval.
        effective_approved = (
            bool(approved) if existing is None
            else bool(existing[5]) if not content_changed
            else False
        )
        selected_freshness = freshness_class or (str(existing[8]) if existing else "static")
        if ttl_seconds is not None:
            expires_at = timestamp + ttl_seconds
            stored_ttl_seconds = ttl_seconds
        elif clear_expiry:
            expires_at = None
            stored_ttl_seconds = None
        elif existing is not None:
            # Editing without changing expiry must not silently reset a review window.
            expires_at = existing[7]
            stored_ttl_seconds = existing[9]
        else:
            expires_at = None
            stored_ttl_seconds = None
        if selected_freshness == "volatile" and (expires_at is None or stored_ttl_seconds is None):
            raise ValueError("Volatile knowledge requires a bounded expiry and must be re-verified before renewal.")
        connection.execute(
            """INSERT INTO support_knowledge_entries
            (entry_id, category, language, answer, source_url, source_title,
             approved, enabled, expires_at, freshness_class, ttl_seconds, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(entry_id) DO UPDATE SET
              category=excluded.category, language=excluded.language,
              answer=excluded.answer, source_url=excluded.source_url,
              source_title=excluded.source_title, approved=excluded.approved,
              enabled=excluded.enabled, expires_at=excluded.expires_at,
              freshness_class=excluded.freshness_class, ttl_seconds=excluded.ttl_seconds,
              updated_at=excluded.updated_at""",
            (entry_id, category, language, answer.strip(), source_url[:2048],
             source_title[:200], int(effective_approved), int(enabled), expires_at,
             selected_freshness, stored_ttl_seconds, timestamp),
        )
        connection.execute(
            "DELETE FROM support_knowledge_variants WHERE entry_id = ?", (entry_id,)
        )
        connection.executemany(
            "INSERT INTO support_knowledge_variants(normalized_question, entry_id) VALUES (?, ?)",
            [(variant, entry_id) for variant in variants],
        )
        # Content/provenance/freshness-class edits invalidate verification.
        # Changing a volatile review interval also requires a fresh source check;
        # otherwise an administrator could extend expiry without re-verifying.
        verification_policy_changed = (
            existing is not None
            and selected_freshness == "volatile"
            and stored_ttl_seconds != existing[9]
        )
        if content_changed or verification_policy_changed:
            connection.execute(
                "DELETE FROM support_knowledge_verifications WHERE entry_id = ?", (entry_id,)
            )
        # Bound the shared knowledge store. Oldest entries are pruned only when
        # capacity is exceeded; active approved entries are not silently evicted.
        count = int(connection.execute("SELECT COUNT(*) FROM support_knowledge_entries").fetchone()[0])
        if count > _MAX_ENTRIES:
            raise ValueError("Support knowledge capacity reached; remove an entry before adding another.")



_ENGLISH_STOP_WORDS = {
    "a", "an", "and", "are", "can", "could", "do", "does", "for", "how",
    "i", "in", "is", "it", "me", "my", "of", "on", "or", "please", "the",
    "to", "what", "when", "where", "which", "who", "why", "with", "would",
    "you", "your",
}
_WELSH_STOP_WORDS = {
    "a", "ac", "alla", "allai", "am", "ar", "beth", "ble", "dylwn", "fy",
    "gall", "gyda", "i", "mae", "neu", "o", "os", "pam", "pryd", "sut",
    "y", "yr", "yw",
}


def _meaningful_tokens(value: str, language: str) -> set[str]:
    stop_words = _ENGLISH_STOP_WORDS if language == "en" else _WELSH_STOP_WORDS
    return {
        token for token in normalize_question(value).split()
        if token not in stop_words and len(token) > 1
    }


def _rank_approved_variants(
    question: str,
    *,
    language: str,
    database_path: Path,
    now: float,
) -> list[dict[str, object]]:
    """Rank bounded approved variants once for direct and context-assisted retrieval."""
    query_tokens = _meaningful_tokens(question, language)
    if len(query_tokens) < 3:
        return []
    try:
        with _database(database_path) as connection:
            rows = connection.execute(
                """SELECT e.entry_id, e.answer, e.source_url, e.source_title,
                          e.category, e.language, v.normalized_question, verification.verified_at
                FROM support_knowledge_variants v
                JOIN support_knowledge_entries e ON e.entry_id = v.entry_id
                LEFT JOIN support_knowledge_verifications verification
                  ON verification.entry_id = e.entry_id
                WHERE e.approved = 1 AND e.enabled = 1
                  AND (e.expires_at IS NULL OR e.expires_at > ?)
                  AND (e.freshness_class = 'static' OR verification.verified_at IS NOT NULL)
                  AND e.language IN (?, 'both')
                LIMIT ?""",
                (now, language, _MAX_ENTRIES * _MAX_VARIANTS),
            ).fetchall()
    except sqlite3.Error:
        return []

    best_by_entry: dict[str, dict[str, object]] = {}
    for entry_id, answer, source_url, source_title, category, entry_language, variant, verified_at in rows:
        variant_tokens = _meaningful_tokens(variant, language)
        if len(variant_tokens) < 3:
            continue
        overlap = len(query_tokens & variant_tokens)
        # Welsh mutations and inflected forms can make a short phrase differ
        # by one token. Permit two shared terms for context retrieval only;
        # the stricter direct-answer confidence gate remains unchanged.
        minimum_overlap = 2 if language == "cy" else 3
        if overlap < minimum_overlap:
            continue
        containment = overlap / min(len(query_tokens), len(variant_tokens))
        jaccard = overlap / len(query_tokens | variant_tokens)
        score = 0.85 * containment + 0.15 * jaccard
        current = best_by_entry.get(entry_id)
        if current is None or score > float(current["score"]):
            if not isinstance(answer, str) or not answer.strip() or len(answer) > _MAX_ANSWER:
                continue
            best_by_entry[entry_id] = {
                "entry_id": entry_id,
                "answer": answer,
                "source_url": source_url,
                "source_title": source_title,
                "category": category,
                "language": entry_language,
                "question_variant": variant,
                "last_verified_at": verified_at,
                "score": round(score, 4),
            }
    return sorted(
        best_by_entry.values(),
        key=lambda item: (-float(item["score"]), str(item["entry_id"])),
    )


def _record_lookup_metric(database_path: Path, metric: str, timestamp: float) -> None:
    """Persist an aggregate counter only; never store the question or account."""
    if metric not in {"exact_hit", "lexical_hit", "context_hit", "miss"}:
        return
    connection: sqlite3.Connection | None = None
    try:
        # A very short busy timeout keeps observability from holding up chat
        # when another local task briefly owns the SQLite write lock.
        connection = sqlite3.connect(database_path, timeout=0.05)
        connection.execute("PRAGMA busy_timeout = 50")
        connection.execute(
            """INSERT INTO support_knowledge_metrics(metric_key, count, updated_at)
            VALUES (?, 1, ?)
            ON CONFLICT(metric_key) DO UPDATE SET
                count = count + 1, updated_at = excluded.updated_at""",
            (metric, timestamp),
        )
        connection.commit()
    except sqlite3.Error:
        # Metrics are observational and must never delay or block a customer answer.
        return
    finally:
        if connection is not None:
            connection.close()



def _record_direct_lookup_duration(
    database_path: Path, duration_ms: float, timestamp: float
) -> None:
    """Store aggregate direct-answer lookup timing without retaining question or user data."""
    if not isinstance(duration_ms, (int, float)) or isinstance(duration_ms, bool):
        return
    duration = max(0.0, min(float(duration_ms), 60_000.0))
    connection: sqlite3.Connection | None = None
    try:
        connection = sqlite3.connect(database_path, timeout=0.05)
        connection.execute("PRAGMA busy_timeout = 50")
        connection.execute(
            """INSERT INTO support_knowledge_fast_path_timing
            (metric_key, sample_count, total_duration_ms, max_duration_ms, updated_at)
            VALUES ('direct_lookup', 1, ?, ?, ?)
            ON CONFLICT(metric_key) DO UPDATE SET
                sample_count = sample_count + 1,
                total_duration_ms = total_duration_ms + excluded.total_duration_ms,
                max_duration_ms = MAX(max_duration_ms, excluded.max_duration_ms),
                updated_at = excluded.updated_at""",
            (duration, duration, timestamp),
        )
        connection.commit()
    except sqlite3.Error:
        # Timing is observational and must never delay or block a customer answer.
        return
    finally:
        if connection is not None:
            connection.close()


def get_lookup_metrics(*, database_path: Path) -> dict[str, int | float]:
    """Return privacy-safe aggregate lookup counters for administrator reporting."""
    defaults: dict[str, int | float] = {
        "exact_hits": 0, "lexical_hits": 0, "context_hits": 0, "misses": 0,
        "approved_answers_served": 0, "model_calls_avoided": 0,
        "total_lookups": 0, "updated_at": 0,
        "direct_lookup_timing_samples": 0, "direct_lookup_avg_ms": 0.0,
        "direct_lookup_max_ms": 0.0,
    }
    try:
        with closing(_database(database_path)) as connection:
            rows = connection.execute(
                "SELECT metric_key, count, updated_at FROM support_knowledge_metrics"
            ).fetchall()
    except sqlite3.Error:
        return defaults
    values = {str(key): (int(count), float(updated)) for key, count, updated in rows}
    exact = values.get("exact_hit", (0, 0))[0]
    lexical = values.get("lexical_hit", (0, 0))[0]
    context = values.get("context_hit", (0, 0))[0]
    misses = values.get("miss", (0, 0))[0]
    defaults.update({
        "exact_hits": exact,
        "lexical_hits": lexical,
        "context_hits": context,
        "misses": misses,
        "approved_answers_served": exact + lexical,
        "model_calls_avoided": exact + lexical,
        "total_lookups": exact + lexical + context + misses,
        "updated_at": max((item[1] for item in values.values()), default=0),
    })
    try:
        with closing(_database(database_path)) as connection:
            timing = connection.execute(
                "SELECT sample_count, total_duration_ms, max_duration_ms FROM support_knowledge_fast_path_timing WHERE metric_key = 'direct_lookup'"
            ).fetchone()
        if timing is not None:
            samples = int(timing[0])
            defaults.update({
                "direct_lookup_timing_samples": samples,
                "direct_lookup_avg_ms": round(float(timing[1]) / samples, 3) if samples else 0.0,
                "direct_lookup_max_ms": round(float(timing[2]), 3),
            })
    except sqlite3.Error:
        # Older or temporarily unavailable metrics must not affect chat.
        pass
    return defaults


def resolve_approved_knowledge(
    question: str,
    *,
    language: str = "en",
    database_path: Path,
    now: float | None = None,
    allow_direct: bool = True,
    context_limit: int = 3,
    context_minimum_score: float = 0.55,
) -> tuple[str | None, list[dict[str, object]]]:
    """Resolve a direct approved answer or return bounded passages for model context."""
    normalized = normalize_question(question)
    if not normalized or language not in {"en", "cy"}:
        return None, []
    if not isinstance(context_limit, int) or isinstance(context_limit, bool) or not 1 <= context_limit <= 3:
        raise ValueError("Knowledge context limit must be between 1 and 3.")
    if (
        not isinstance(context_minimum_score, (int, float))
        or isinstance(context_minimum_score, bool)
        or not 0.1 <= context_minimum_score <= 1.0
    ):
        raise ValueError("Knowledge context threshold must be between 0.1 and 1.0.")
    timestamp = time.time() if now is None else float(now)
    lookup_started = time.perf_counter()
    try:
        with _database(database_path) as connection:
            row = connection.execute(
                """SELECT e.entry_id, e.answer, e.source_url, e.source_title,
                          e.category, e.language, verification.verified_at
                FROM support_knowledge_variants v
                JOIN support_knowledge_entries e ON e.entry_id = v.entry_id
                LEFT JOIN support_knowledge_verifications verification
                  ON verification.entry_id = e.entry_id
                WHERE v.normalized_question = ?
                  AND e.approved = 1 AND e.enabled = 1
                  AND (e.expires_at IS NULL OR e.expires_at > ?)
                  AND (e.freshness_class = 'static' OR verification.verified_at IS NOT NULL)
                  AND e.language IN (?, 'both')
                LIMIT 1""",
                (normalized, timestamp, language),
            ).fetchone()
    except sqlite3.Error:
        # Knowledge storage is an optimisation, never a dependency for chat.
        return None, []

    if row is not None:
        entry = {
            "entry_id": row[0],
            "answer": row[1],
            "source_url": row[2],
            "source_title": row[3],
            "category": row[4],
            "language": row[5],
            "question_variant": normalized,
            "last_verified_at": row[6],
            "score": 1.0,
        }
        if allow_direct:
            _record_lookup_metric(database_path, "exact_hit", timestamp)
            _record_direct_lookup_duration(database_path, (time.perf_counter() - lookup_started) * 1000, timestamp)
            answer = str(row[1])
            source_url = str(row[2])
            source_line = f"\n\nSource: {source_url}"
            if source_url and source_url not in answer:
                answer += source_line
            return answer, []
        _record_lookup_metric(database_path, "context_hit", timestamp)
        return None, [entry]

    ranked = _rank_approved_variants(
        question, language=language, database_path=database_path, now=timestamp
    )
    direct_match = bool(
        ranked
        and float(ranked[0]["score"]) >= 0.92
        and (len(ranked) == 1 or float(ranked[0]["score"]) - float(ranked[1]["score"]) >= 0.08)
    )
    if direct_match and allow_direct:
        _record_lookup_metric(database_path, "lexical_hit", timestamp)
        _record_direct_lookup_duration(database_path, (time.perf_counter() - lookup_started) * 1000, timestamp)
        answer = str(ranked[0]["answer"])
        source_url = str(ranked[0]["source_url"])
        source_line = f"\n\nSource: {source_url}"
        if source_url and source_url not in answer:
            answer += source_line
        return answer, []

    context_entries = [
        item for item in ranked
        if float(item["score"]) >= float(context_minimum_score)
    ][:context_limit]
    _record_lookup_metric(
        database_path, "context_hit" if context_entries else "miss", timestamp
    )
    return None, context_entries


def retrieve_approved_context(
    question: str,
    *,
    language: str = "en",
    database_path: Path,
    now: float | None = None,
    limit: int = 3,
    minimum_score: float = 0.55,
) -> list[dict[str, object]]:
    """Return relevant approved passages for model synthesis, never direct answers."""
    _answer, entries = resolve_approved_knowledge(
        question,
        language=language,
        database_path=database_path,
        now=now,
        allow_direct=False,
        context_limit=limit,
        context_minimum_score=minimum_score,
    )
    return entries


def lookup_approved_answer(
    question: str,
    *,
    language: str = "en",
    database_path: Path,
    now: float | None = None,
) -> str | None:
    """Return exact or very high-confidence approved knowledge; uncertain matches fall through."""
    answer, _context = resolve_approved_knowledge(
        question, language=language, database_path=database_path, now=now
    )
    return answer

def mark_entry_verified(
    entry_id: str,
    *,
    database_path: Path,
    now: float | None = None,
) -> float | None:
    """Record an administrator-confirmed source review without changing entry content."""
    if not isinstance(entry_id, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,79}", entry_id):
        raise ValueError("Invalid knowledge entry identifier.")
    timestamp = time.time() if now is None else float(now)
    if not isinstance(timestamp, (int, float)) or isinstance(timestamp, bool) or timestamp <= 0:
        raise ValueError("Verification timestamp must be positive.")
    with closing(_database(database_path)) as connection, connection:
        entry = connection.execute(
            "SELECT freshness_class, ttl_seconds FROM support_knowledge_entries WHERE entry_id = ?",
            (entry_id,),
        ).fetchone()
        if entry is None:
            return None
        if str(entry[0]) == "volatile":
            ttl = entry[1]
            if isinstance(ttl, bool) or not isinstance(ttl, int) or not 60 <= ttl <= 365 * 24 * 60 * 60:
                raise ValueError("Volatile knowledge has no valid review interval.")
            connection.execute(
                "UPDATE support_knowledge_entries SET expires_at = ?, updated_at = ? WHERE entry_id = ?",
                (timestamp + ttl, timestamp, entry_id),
            )
        cursor = connection.execute(
            "UPDATE support_knowledge_verifications SET verified_at = ? WHERE entry_id = ?",
            (timestamp, entry_id),
        )
        if cursor.rowcount == 0:
            cursor = connection.execute(
                "INSERT INTO support_knowledge_verifications(entry_id, verified_at) "
                "SELECT entry_id, ? FROM support_knowledge_entries WHERE entry_id = ?",
                (timestamp, entry_id),
            )
        return timestamp if cursor.rowcount == 1 else None


def list_entries(
    *,
    database_path: Path,
    status: str = "all",
    category: str | None = None,
    language: str | None = None,
    search: str = "",
    limit: int = 100,
) -> list[dict[str, object]]:
    """Return bounded administrator-facing knowledge records and their variants."""
    if status not in {"all", "pending", "approved", "disabled", "expired", "review"}:
        raise ValueError("Invalid knowledge status filter.")
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 1000:
        raise ValueError("Knowledge list limit must be between 1 and 1000.")
    if category is not None and not re.fullmatch(r"[a-z0-9][a-z0-9_.-]{0,39}", category):
        raise ValueError("Invalid knowledge category.")
    if language is not None and language not in {"en", "cy", "both"}:
        raise ValueError("Invalid knowledge language.")
    if not isinstance(search, str) or len(search) > 120:
        raise ValueError("Knowledge search must be 120 characters or fewer.")
    search_term = search.casefold().strip()
    now = time.time()
    clauses: list[str] = []
    values: list[object] = []
    if category is not None:
        clauses.append("e.category = ?")
        values.append(category)
    if language is not None:
        clauses.append("e.language = ?")
        values.append(language)
    if status == "pending":
        clauses.append("e.approved = 0")
    elif status == "approved":
        clauses.extend(["e.approved = 1", "e.enabled = 1", "(e.expires_at IS NULL OR e.expires_at > ?)"])
        values.append(now)
    elif status == "disabled":
        clauses.append("e.enabled = 0")
    elif status == "expired":
        clauses.extend(["e.expires_at IS NOT NULL", "e.expires_at <= ?"])
        values.append(now)
    elif status == "review":
        clauses.extend(["e.freshness_class = 'volatile'", "(v.verified_at IS NULL OR e.expires_at IS NULL OR e.expires_at <= ?)"])
        values.append(now)
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    with closing(_database(database_path)) as connection:
        rows = connection.execute(
            "SELECT e.entry_id, e.category, e.language, e.answer, e.source_url, "
            "e.source_title, e.approved, e.enabled, e.expires_at, v.verified_at, e.updated_at, "
            "e.freshness_class, e.ttl_seconds "
            "FROM support_knowledge_entries e "
            "LEFT JOIN support_knowledge_verifications v ON v.entry_id = e.entry_id" + where +
            " ORDER BY e.updated_at DESC, e.entry_id LIMIT ?",
            (*values, _MAX_ENTRIES),
        ).fetchall()
        result = []
        for row in rows:
            variants = connection.execute(
                "SELECT normalized_question FROM support_knowledge_variants "
                "WHERE entry_id = ? ORDER BY normalized_question",
                (row[0],),
            ).fetchall()
            result.append({
                "entry_id": row[0], "category": row[1], "language": row[2],
                "answer": row[3], "source_url": row[4], "source_title": row[5],
                "approved": bool(row[6]), "enabled": bool(row[7]),
                "expires_at": row[8], "last_verified_at": row[9], "updated_at": row[10],
                "freshness_class": row[11], "ttl_seconds": row[12],
                "question_variants": [item[0] for item in variants],
                "stale": row[8] is not None and row[8] <= now,
                "review_needed": row[11] == "volatile" and (row[9] is None or row[8] is None or row[8] <= now),
            })
        if search_term:
            result = [
                entry for entry in result
                if search_term in " ".join((
                    str(entry["entry_id"]), str(entry["category"]), str(entry["answer"]),
                    str(entry["source_url"]), str(entry["source_title"]),
                    " ".join(str(item) for item in entry["question_variants"]),
                )).casefold()
            ]
        return result[:limit]


def set_entry_state(
    entry_id: str,
    *,
    approved: bool | None = None,
    enabled: bool | None = None,
    database_path: Path,
    now: float | None = None,
) -> bool:
    """Change approval/enabled state without rewriting knowledge content."""
    if not isinstance(entry_id, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,79}", entry_id):
        raise ValueError("Invalid knowledge entry identifier.")
    if approved is None and enabled is None:
        raise ValueError("At least one knowledge state change is required.")
    if approved is not None and not isinstance(approved, bool):
        raise ValueError("Approval state must be boolean.")
    if enabled is not None and not isinstance(enabled, bool):
        raise ValueError("Enabled state must be boolean.")
    assignments = []
    values: list[object] = []
    if approved is not None:
        assignments.append("approved = ?")
        values.append(int(approved))
    if enabled is not None:
        assignments.append("enabled = ?")
        values.append(int(enabled))
    assignments.append("updated_at = ?")
    values.append(time.time() if now is None else float(now))
    values.append(entry_id)
    with closing(_database(database_path)) as connection, connection:
        cursor = connection.execute(
            "UPDATE support_knowledge_entries SET " + ", ".join(assignments) + " WHERE entry_id = ?",
            values,
        )
        return cursor.rowcount == 1


def delete_entry(entry_id: str, *, database_path: Path) -> bool:
    """Delete one entry and its question variants atomically."""
    if not isinstance(entry_id, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,79}", entry_id):
        raise ValueError("Invalid knowledge entry identifier.")
    with closing(_database(database_path)) as connection, connection:
        cursor = connection.execute(
            "DELETE FROM support_knowledge_entries WHERE entry_id = ?", (entry_id,)
        )
        return cursor.rowcount == 1
