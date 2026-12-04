"""Low-priority scheduled refresh of curated public research topics."""
from __future__ import annotations

import asyncio
import logging
import sqlite3
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from orinoco.adaptive_cpu import read_cpu_usage_seconds
from orinoco.db import get_database_path
from orinoco.llm.runtime import generation_capacity, generation_lock
from orinoco.resources import detect_resources
from orinoco.research.cache import get_cached_results, store_cached_results
from orinoco.research.intent import research_cache_ttl_seconds
from orinoco.research.searxng import SearchUnavailable, SearXNGClient
from orinoco.research.topics import RESEARCH_TOPICS, ResearchTopic
from orinoco.runtime_settings import get_runtime_setting

logger = logging.getLogger("orinoco.research.refresh")

_MEMORY_RESERVE_BYTES = 512 * 1024 * 1024
_CPU_PRESSURE_LIMIT = 0.80
_STARTUP_DELAY_SECONDS = 300
_BUSY_RETRY_SECONDS = 300
_DISABLED_RECHECK_SECONDS = 60


def enabled_refresh_topics() -> tuple[ResearchTopic, ...]:
    """Return only administrator-selected topics when background refresh is allowed."""
    if not (
        bool(get_runtime_setting("research.background_refresh_enabled"))
        and bool(get_runtime_setting("research.cache_enabled"))
        and bool(get_runtime_setting("modules.web_research"))
    ):
        return ()
    return tuple(topic for topic in RESEARCH_TOPICS if bool(get_runtime_setting(topic.setting_key)))


async def has_low_priority_headroom() -> bool:
    """Yield to active inference, a full chat queue, CPU pressure or low free memory."""
    if generation_lock.locked() or generation_capacity.locked():
        return False

    profile = detect_resources()
    available = profile.memory_available_bytes
    if available is not None and profile.memory_limit_bytes is not None:
        reserve = max(_MEMORY_RESERVE_BYTES, profile.memory_limit_bytes // 10)
        if available < reserve:
            return False

    before = read_cpu_usage_seconds()
    started = time.monotonic()
    await asyncio.sleep(0.25)
    after = read_cpu_usage_seconds()
    elapsed = max(0.001, time.monotonic() - started)
    if before is not None and after is not None and after >= before:
        pressure = (after - before) / (elapsed * max(1, profile.cpu_count))
        if pressure >= _CPU_PRESSURE_LIMIT:
            return False

    return not generation_lock.locked() and not generation_capacity.locked()


async def run_refresh_cycle(
    *,
    database_path: Path | None = None,
    search_client_factory: Callable[[], Any] = SearXNGClient,
    priority_check: Callable[[], Awaitable[bool]] = has_low_priority_headroom,
    delay_seconds: float = 20.0,
    topics: tuple[ResearchTopic, ...] | None = None,
) -> bool:
    """Refresh stale curated topics sequentially; return false when deferred for workload."""
    selected_topics = enabled_refresh_topics() if topics is None else topics
    if not selected_topics:
        return True

    selected_database = database_path or get_database_path()
    interval_minutes = int(get_runtime_setting("research.refresh_interval_hours")) * 60

    for index, topic in enumerate(selected_topics):
        ttl_seconds = research_cache_ttl_seconds(topic.query, interval_minutes)
        try:
            cached = await asyncio.to_thread(
                get_cached_results,
                topic.query,
                database_path=selected_database,
                max_age_seconds=ttl_seconds,
                namespace=f"topic:{topic.key}",
            )
        except (OSError, sqlite3.Error, TypeError, ValueError):
            cached = None
        if cached:
            continue

        if not await priority_check():
            logger.info(
                "Background research refresh deferred while Orinoco is busy",
                extra={"event_code": "research.refresh_deferred", "topic_key": topic.key},
            )
            return False

        client: SearXNGClient | None = None
        results: list[dict[str, str]] = []
        try:
            client = search_client_factory()
            results = await client.search(topic.query, limit=5)
        except (SearchUnavailable, ValueError, OSError) as exc:
            logger.warning(
                "Background research refresh failed for topic %s (%s)",
                topic.key,
                type(exc).__name__,
                extra={"event_code": "research.refresh_failed", "topic_key": topic.key},
            )
        except Exception as exc:
            logger.warning(
                "Background research refresh failed for topic %s (%s)",
                topic.key,
                type(exc).__name__,
                extra={"event_code": "research.refresh_failed", "topic_key": topic.key},
            )
        finally:
            if client is not None:
                try:
                    await client.aclose()
                except Exception as exc:
                    logger.warning(
                        "Background research client cleanup failed (%s)",
                        type(exc).__name__,
                        extra={"event_code": "research.refresh_cleanup_failed", "topic_key": topic.key},
                    )

        if results:
            try:
                await asyncio.to_thread(
                    store_cached_results,
                    topic.query,
                    results,
                    database_path=selected_database,
                    ttl_seconds=ttl_seconds,
                    namespace=f"topic:{topic.key}",
                )
                logger.info(
                    "Background research knowledge refreshed for topic %s (%s sources)",
                    topic.key,
                    len(results),
                    extra={
                        "event_code": "research.refresh_completed",
                        "topic_key": topic.key,
                        "source_count": len(results),
                    },
                )
            except (OSError, sqlite3.Error, TypeError, ValueError) as exc:
                logger.warning(
                    "Background research cache write failed for topic %s (%s)",
                    topic.key,
                    type(exc).__name__,
                    extra={"event_code": "research.refresh_cache_failed", "topic_key": topic.key},
                )
        else:
            logger.info(
                "Background research returned no sources for topic %s",
                topic.key,
                extra={"event_code": "research.refresh_empty", "topic_key": topic.key},
            )

        if delay_seconds > 0 and index < len(selected_topics) - 1:
            await asyncio.sleep(delay_seconds)

    return True


async def research_refresh_loop() -> None:
    """Run staggered background refresh cycles without competing with chat inference."""
    await asyncio.sleep(_STARTUP_DELAY_SECONDS)
    while True:
        selected_topics = enabled_refresh_topics()
        if not selected_topics:
            await asyncio.sleep(_DISABLED_RECHECK_SECONDS)
            continue

        try:
            completed = await run_refresh_cycle(topics=selected_topics)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning(
                "Background research cycle failed (%s)",
                type(exc).__name__,
                extra={"event_code": "research.refresh_cycle_failed"},
            )
            completed = False

        if not completed:
            await asyncio.sleep(_BUSY_RETRY_SECONDS)
            continue

        interval_minutes = int(get_runtime_setting("research.refresh_interval_hours")) * 60
        next_checks = [
            research_cache_ttl_seconds(topic.query, interval_minutes)
            for topic in selected_topics
        ]
        await asyncio.sleep(max(60, min(next_checks)))
