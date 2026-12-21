from __future__ import annotations

import pytest

from orinoco_host_worker.resources import GIB, MIB, recommend_capacity


def test_large_host_keeps_os_worker_and_safety_reserves():
    plan = recommend_capacity(
        memory_total_bytes=16 * GIB,
        memory_available_bytes=15 * GIB,
        cpu_count=16,
        disk_total_bytes=500 * GIB,
        disk_free_bytes=400 * GIB,
    )
    memory = plan["memory"]
    assert memory["os_reserve_bytes"] >= GIB
    assert memory["worker_reserve_bytes"] == 256 * MIB
    assert memory["safety_headroom_bytes"] >= 512 * MIB
    assert memory["scope"] == "host_memavailable_snapshot"
    assert memory["configured_server_allocations_included"] is False
    assert 0 < memory["recommended_additional_memory_bytes"] < 16 * GIB
    assert plan["cpu"]["recommended_cpu_capacity"] < 16
    assert plan["cpu"]["capacity_is_dedicated"] is False
    assert plan["disk"]["recommended_root_storage_bytes"] < 400 * GIB
    assert plan["disk"]["scope"] == "root_filesystem_only"
    assert plan["disk"]["game_storage_capacity_verified"] is False
    assert plan["capacity_is_advisory"] is True
    assert plan["requires_staff_review"] is False


def test_small_host_is_conservative_and_flags_pressure():
    plan = recommend_capacity(
        memory_total_bytes=2 * GIB,
        memory_available_bytes=700 * MIB,
        cpu_count=2,
        disk_total_bytes=40 * GIB,
        disk_free_bytes=8 * GIB,
        load_1m=2.0,
    )
    assert plan["memory"]["recommended_additional_memory_bytes"] == 0
    assert plan["disk"]["recommended_root_storage_bytes"] == 0
    assert "current_memory_pressure" in plan["warnings"]
    assert "current_cpu_pressure" in plan["warnings"]
    assert plan["requires_staff_review"] is True


@pytest.mark.parametrize(
    "kwargs",
    [
        {"memory_total_bytes": 0, "memory_available_bytes": 1, "cpu_count": 1, "disk_free_bytes": 1},
        {"memory_total_bytes": 10, "memory_available_bytes": 11, "cpu_count": 1, "disk_free_bytes": 1},
        {"memory_total_bytes": 10, "memory_available_bytes": 1, "cpu_count": 0, "disk_free_bytes": 1},
        {"memory_total_bytes": 10, "memory_available_bytes": 1, "cpu_count": 1, "disk_free_bytes": 11, "disk_total_bytes": 10},
        {"memory_total_bytes": 10, "memory_available_bytes": 1, "cpu_count": 1, "disk_free_bytes": 1, "load_1m": float("nan")},
    ],
)
def test_invalid_capacity_inputs_fail_closed(kwargs):
    with pytest.raises(ValueError):
        recommend_capacity(**kwargs)


def test_zero_available_memory_and_disk_produce_review_not_crash():
    plan = recommend_capacity(
        memory_total_bytes=4 * GIB,
        memory_available_bytes=0,
        cpu_count=4,
        disk_total_bytes=100 * GIB,
        disk_free_bytes=0,
    )
    assert plan["memory"]["recommended_additional_memory_bytes"] == 0
    assert plan["disk"]["recommended_root_storage_bytes"] == 0
    assert plan["requires_staff_review"] is True
