"""Adaptive, customer-consented, read-only Pterodactyl monitoring worker."""

from __future__ import annotations

import asyncio
import math
import os
import time
from datetime import UTC, datetime, timedelta

from orinoco.db import (
    claim_due_hosting_monitoring_subscription,
    complete_hosting_monitoring_check,
    get_hosting_client_credential,
    get_hosting_monitoring_scheduler_stats,
    hosting_monitoring_lease_is_current,
    initialise_database,
    disable_hosting_monitoring_subscription,
    release_hosting_monitoring_lease,
    update_hosting_monitoring_provider_state,
)
from orinoco.heartbeats import write_heartbeat
from orinoco.hosting.credentials import decrypt_client_token
from orinoco.hosting.pterodactyl import (
    PterodactylError,
    PterodactylRateLimitError,
    configured_panel_origin,
    get_server_resources,
    list_accessible_servers,
)
from orinoco.resources import get_resource_profile
from orinoco.runtime_settings import get_runtime_setting, load_runtime_settings


POLL_SECONDS = 5
HEARTBEAT_SECONDS = 20
LEASE_SECONDS = 120


def monitoring_enabled() -> bool:
    """Monitoring is active only when both the parent integration and module are enabled."""
    return bool(get_runtime_setting("modules.hosting_support")) and bool(
        get_runtime_setting("modules.hosting_monitoring")
    )


def _load_ratio() -> float:
    """Return a bounded one-minute load average divided by available CPU capacity."""
    try:
        load = float(os.getloadavg()[0])
        # Use the effective cgroup/affinity CPU allocation, not the host's
        # reported CPU count, which can substantially overstate VPS capacity.
        cores = max(1, get_resource_profile().cpu_count)
    except (AttributeError, OSError, TypeError, ValueError):
        return 0.0
    if load < 0:
        return 0.0
    return min(8.0, load / cores)


def compute_adaptive_interval(
    base_interval_seconds: int,
    current_interval_seconds: int | None,
    *,
    load_ratio: float,
    queue_lag_seconds: int,
    api_latency_ms: int,
    provider_failures: int,
    stable_successes: int,
) -> int:
    """Increase cadence gradually under pressure and recover only after stable success."""
    if isinstance(base_interval_seconds, bool) or base_interval_seconds not in {600, 900, 1200, 1800}:
        raise ValueError("Unsupported base monitoring interval.")
    if current_interval_seconds is not None and (
        isinstance(current_interval_seconds, bool)
        or not 600 <= current_interval_seconds <= 3600
    ):
        raise ValueError("Unsupported current monitoring interval.")
    if (
        isinstance(load_ratio, bool)
        or not isinstance(load_ratio, (int, float))
        or not math.isfinite(load_ratio)
        or not 0 <= load_ratio <= 8
    ):
        raise ValueError("System load ratio must be finite and between 0 and 8.")

    metric_limits = {
        "queue_lag_seconds": (queue_lag_seconds, 0, 604800),
        "api_latency_ms": (api_latency_ms, 0, 3600000),
        "provider_failures": (provider_failures, 0, 1000),
        "stable_successes": (stable_successes, 0, 1000),
    }
    for name, (value, minimum, maximum) in metric_limits.items():
        if (
            isinstance(value, bool)
            or not isinstance(value, int)
            or not minimum <= value <= maximum
        ):
            raise ValueError(f"{name} is outside its supported bounds.")

    current = current_interval_seconds or base_interval_seconds
    if (
        load_ratio >= 1.5
        or queue_lag_seconds >= 300
        or api_latency_ms >= 5000
        or provider_failures >= 3
    ):
        target = min(3600, base_interval_seconds * 2)
        return max(current, target)
    if (
        load_ratio >= 0.75
        or queue_lag_seconds >= 60
        or api_latency_ms >= 2000
        or provider_failures >= 1
    ):
        target = min(3600, int(base_interval_seconds * 1.5))
        return max(current, target)
    if stable_successes >= 3:
        return base_interval_seconds
    return max(current, base_interval_seconds)


def _safe_latency_ms(started: float) -> int:
    return max(0, min(3_600_000, int((time.perf_counter() - started) * 1000)))


async def process_claimed_job(job: dict[str, object]) -> bool:
    """Run one leased check after revalidating customer consent and provider ownership."""
    user_id = int(job["user_id"])
    identifier = str(job["server_identifier"])
    lease_token = str(job["lease_token"])
    base_interval = int(job["interval_seconds"])
    now = datetime.now(UTC)
    try:
        if not monitoring_enabled():
            release_hosting_monitoring_lease(user_id, identifier, lease_token)
            return False
        if not hosting_monitoring_lease_is_current(user_id, identifier, lease_token):
            return False

        credential = get_hosting_client_credential(user_id)
        if credential is None:
            disable_hosting_monitoring_subscription(user_id, identifier)
            return False
        origin = configured_panel_origin()
        if origin != credential["panel_origin"]:
            disable_hosting_monitoring_subscription(user_id, identifier)
            return False
        token = decrypt_client_token(credential["encrypted_token"])

        started = time.perf_counter()
        accessible = await list_accessible_servers(origin, token)
        if not monitoring_enabled():
            release_hosting_monitoring_lease(user_id, identifier, lease_token)
            return False
        if not hosting_monitoring_lease_is_current(user_id, identifier, lease_token):
            return False
        if sum(1 for server in accessible if server.get("identifier") == identifier) != 1:
            # Panel permissions or ownership have changed: fail closed and stop scheduling.
            disable_hosting_monitoring_subscription(user_id, identifier)
            return False

        snapshot = await get_server_resources(origin, token, identifier)
        latency_ms = _safe_latency_ms(started)
        if not monitoring_enabled():
            release_hosting_monitoring_lease(user_id, identifier, lease_token)
            return False
        if not hosting_monitoring_lease_is_current(user_id, identifier, lease_token):
            return False
        # A key replacement, unlink, opt-out or suspension during the request
        # invalidates the lease; completion will then be rejected by the database.
        stats = get_hosting_monitoring_scheduler_stats()
        lag = max(0, int((now - datetime.fromisoformat(str(job["next_due_at"]))).total_seconds()))
        effective_interval = compute_adaptive_interval(
            base_interval,
            int(job["effective_interval_seconds"]) if job.get("effective_interval_seconds") is not None else None,
            load_ratio=_load_ratio(),
            queue_lag_seconds=max(lag, int(stats["maximum_lag_seconds"])),
            api_latency_ms=latency_ms,
            provider_failures=int(stats["provider_consecutive_failures"]),
            stable_successes=int(job["stable_successes"]),
        )
        next_due = datetime.now(UTC) + timedelta(seconds=effective_interval)
        update_hosting_monitoring_provider_state(latency_ms=latency_ms, failed=False)
        return complete_hosting_monitoring_check(
            user_id,
            identifier,
            lease_token,
            observed_state=str(snapshot.get("current_state", "unknown")),
            success=True,
            next_due_at=next_due,
            latency_ms=latency_ms,
            scheduler_lag_seconds=min(604800, lag),
            effective_interval_seconds=effective_interval,
        )
    except PterodactylRateLimitError as exc:
        retry_seconds = max(1, min(3600, int(exc.retry_after_seconds or 60)))
        retry_at = datetime.now(UTC) + timedelta(seconds=retry_seconds)
        update_hosting_monitoring_provider_state(
            retry_after_until=retry_at,
            failed=True,
        )
        return complete_hosting_monitoring_check(
            user_id,
            identifier,
            lease_token,
            observed_state=None,
            success=False,
            next_due_at=retry_at,
            scheduler_lag_seconds=0,
        )
    except (PterodactylError, RuntimeError, ValueError, OSError) as exc:
        stats = get_hosting_monitoring_scheduler_stats()
        failures = min(6, int(stats["provider_consecutive_failures"]))
        backoff = min(3600, 60 * (2 ** failures))
        retry_at = datetime.now(UTC) + timedelta(seconds=backoff)
        update_hosting_monitoring_provider_state(failed=True)
        # Log only the exception class. Provider response bodies, credentials
        # and customer identifiers are never written to worker logs.
        print(f"Orinoco monitoring worker: provider check deferred ({type(exc).__name__}).", flush=True)
        return complete_hosting_monitoring_check(
            user_id,
            identifier,
            lease_token,
            observed_state=None,
            success=False,
            next_due_at=retry_at,
            scheduler_lag_seconds=0,
        )
    except Exception as exc:
        print(f"Orinoco monitoring worker: check failed safely ({type(exc).__name__}).", flush=True)
        retry_at = datetime.now(UTC) + timedelta(seconds=300)
        return complete_hosting_monitoring_check(
            user_id,
            identifier,
            lease_token,
            observed_state=None,
            success=False,
            next_due_at=retry_at,
            scheduler_lag_seconds=0,
        )


async def run_worker() -> None:
    """Poll the durable queue with bounded concurrency and a low-overhead idle mode."""
    tasks: set[asyncio.Task] = set()
    last_heartbeat = 0.0
    while True:
        enabled = monitoring_enabled()
        now_mono = time.monotonic()
        if enabled and now_mono - last_heartbeat >= HEARTBEAT_SECONDS:
            try:
                write_heartbeat("hosting_monitoring")
            except (OSError, ValueError):
                pass
            last_heartbeat = now_mono

        if not enabled:
            if tasks:
                done, _ = await asyncio.wait(tasks, timeout=1, return_when=asyncio.FIRST_COMPLETED)
                for task in done:
                    tasks.discard(task)
                    try:
                        task.result()
                    except Exception:
                        pass
            await asyncio.sleep(10)
            continue

        concurrency = int(get_runtime_setting("hosting.monitoring_max_concurrency"))
        concurrency = max(1, min(8, concurrency))
        while len(tasks) < concurrency:
            job = await asyncio.to_thread(
                claim_due_hosting_monitoring_subscription,
                lease_seconds=LEASE_SECONDS,
                max_concurrency=concurrency,
            )
            if job is None:
                break
            task = asyncio.create_task(process_claimed_job(job))
            tasks.add(task)

        if tasks:
            done, _ = await asyncio.wait(
                tasks,
                timeout=POLL_SECONDS,
                return_when=asyncio.FIRST_COMPLETED,
            )
            for task in done:
                tasks.discard(task)
                try:
                    task.result()
                except Exception:
                    # A single task must never terminate the worker process.
                    pass
        else:
            await asyncio.sleep(POLL_SECONDS)


def main() -> int:
    """Start the worker; it remains idle and lightweight while the module is disabled."""
    from orinoco.db import get_database_path

    initialise_database(get_database_path())
    load_runtime_settings()
    if not monitoring_enabled():
        print("Orinoco hosting monitoring is disabled; worker will exit without polling.", flush=True)
        return 0
    print("Orinoco hosting monitoring worker started (read-only mode).", flush=True)
    try:
        asyncio.run(run_worker())
    except KeyboardInterrupt:
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
