"""Conservative capacity recommendations for a newly enrolled game node.

This module only calculates recommendations. It never changes host limits or
existing customer allocations.
"""
from __future__ import annotations

import math
from typing import Any

MIB = 1024 * 1024
GIB = 1024 * MIB


def _positive_int(value: int | None, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"{name} must be a positive integer.")
    return value


def _nonnegative_int(value: int, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{name} must be a non-negative integer.")
    return value


def recommend_capacity(
    *,
    memory_total_bytes: int,
    memory_available_bytes: int,
    cpu_count: int,
    disk_free_bytes: int,
    disk_total_bytes: int | None = None,
    load_1m: float | None = None,
) -> dict[str, Any]:
    """Return conservative memory, CPU and disk recommendations.

    RAM is physical memory only; swap is deliberately not counted as capacity.
    Linux MemAvailable is used as a live-pressure guard, not as extra RAM.
    CPU values are scheduling guidance, not guaranteed dedicated cores.
    """
    total = _positive_int(memory_total_bytes, "memory_total_bytes")
    available = _nonnegative_int(memory_available_bytes, "memory_available_bytes")
    cpus = _positive_int(cpu_count, "cpu_count")
    free_disk = _nonnegative_int(disk_free_bytes, "disk_free_bytes")
    if available > total:
        raise ValueError("memory_available_bytes cannot exceed physical memory.")
    if disk_total_bytes is not None:
        disk_total = _positive_int(disk_total_bytes, "disk_total_bytes")
        if free_disk > disk_total:
            raise ValueError("disk_free_bytes cannot exceed disk_total_bytes.")
    else:
        disk_total = None
    if load_1m is not None and (not math.isfinite(load_1m) or load_1m < 0):
        raise ValueError("load_1m must be a finite non-negative number.")

    # Keep at least 1 GiB for Ubuntu, or 10% on larger machines.
    os_reserve = max(GIB, math.ceil(total * 0.10))
    # Additional headroom prevents the Panel's allocations consuming every byte.
    safety_headroom = max(512 * MIB, math.ceil(total * 0.05))
    worker_reserve = 256 * MIB
    memory_capacity = max(0, total - os_reserve - safety_headroom - worker_reserve)
    live_memory_capacity = max(0, available - safety_headroom - worker_reserve)
    recommended_memory = min(memory_capacity, live_memory_capacity)

    # Keep at least one logical CPU available to the OS; reserve more on large hosts.
    cpu_reserve = max(1, math.ceil(cpus * 0.10))
    recommended_cpu = max(0, cpus - cpu_reserve)

    # Keep the larger of 10 GiB or 10% of the filesystem free for OS,
    # images/layers, temporary work, logs and operational recovery.
    disk_reserve = max(10 * GIB, math.ceil((disk_total or free_disk) * 0.10))
    recommended_disk = max(0, free_disk - disk_reserve)

    warnings: list[str] = []
    if recommended_memory == 0:
        warnings.append("insufficient_memory_headroom")
    if recommended_cpu == 0:
        warnings.append("no_cpu_capacity_after_os_reserve")
    if recommended_disk == 0:
        warnings.append("insufficient_disk_headroom")
    if available < os_reserve + worker_reserve + safety_headroom:
        warnings.append("current_memory_pressure")
    if load_1m is not None and load_1m >= cpus * 0.8:
        warnings.append("current_cpu_pressure")

    return {
        "schema_version": 1,
        "memory": {
            "physical_bytes": total,
            "available_now_bytes": available,
            "os_reserve_bytes": os_reserve,
            "worker_reserve_bytes": worker_reserve,
            "safety_headroom_bytes": safety_headroom,
            "recommended_additional_memory_bytes": recommended_memory,
            "scope": "host_memavailable_snapshot",
            "configured_server_allocations_included": False,
        },
        "cpu": {
            "logical_cpus": cpus,
            "os_reserve_logical_cpus": cpu_reserve,
            "recommended_cpu_capacity": recommended_cpu,
            "capacity_is_dedicated": False,
        },
        "disk": {
            "total_bytes": disk_total,
            "free_now_bytes": free_disk,
            "operational_reserve_bytes": disk_reserve,
            "recommended_root_storage_bytes": recommended_disk,
            "scope": "root_filesystem_only",
            "game_storage_capacity_verified": False,
        },
        "warnings": warnings,
        "requires_staff_review": bool(warnings),
        "capacity_is_advisory": True,
    }
