"""Tests for cgroup-aware CPU and memory detection."""

from pathlib import Path

import pytest

from orinoco.resources import detect_resources, get_cpu_capacity, parse_cpuset, read_cpu_usage_usec, resolve_ai_threads


def _write(root: Path, relative: str, value: str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value, encoding="ascii")


def test_parse_cpuset_ranges_and_reject_malformed_values() -> None:
    assert parse_cpuset("0-3,6,8-9") == 7
    assert parse_cpuset("") is None
    assert parse_cpuset("3-1") is None
    assert parse_cpuset("0-99999") is None
    assert parse_cpuset("0,x") is None


def test_detects_cgroup_v2_cpu_quota_cpuset_and_memory(tmp_path: Path) -> None:
    _write(tmp_path, "cpu.max", "250000 100000")
    _write(tmp_path, "cpuset.cpus.effective", "0-3,6")
    _write(tmp_path, "memory.max", str(4 * 1024**3))
    _write(tmp_path, "memory.current", str(1024**3))

    profile = detect_resources(
        cgroup_root=tmp_path,
        host_cpu_count=8,
        affinity_cpu_count=6,
    )

    assert profile.cpu_count == 2
    assert profile.memory_limit_bytes == 4 * 1024**3
    assert profile.memory_current_bytes == 1024**3
    assert profile.memory_available_bytes == 3 * 1024**3


def test_detects_cgroup_v1_limits(tmp_path: Path) -> None:
    _write(tmp_path, "cpu/cpu.cfs_quota_us", "150000")
    _write(tmp_path, "cpu/cpu.cfs_period_us", "100000")
    _write(tmp_path, "cpuset/cpuset.cpus", "0-2,5")
    _write(tmp_path, "memory/memory.limit_in_bytes", str(2 * 1024**3))
    _write(tmp_path, "memory/memory.usage_in_bytes", str(512 * 1024**2))

    profile = detect_resources(
        cgroup_root=tmp_path,
        host_cpu_count=8,
        affinity_cpu_count=6,
    )

    assert profile.cpu_count == 1
    assert profile.memory_limit_bytes == 2 * 1024**3
    assert profile.memory_available_bytes == (2 * 1024**3) - (512 * 1024**2)


def test_unlimited_cgroup_memory_does_not_look_like_a_real_limit(tmp_path: Path) -> None:
    _write(tmp_path, "memory.max", "max")
    _write(tmp_path, "memory.current", "123456")

    profile = detect_resources(
        cgroup_root=tmp_path,
        host_cpu_count=6,
        affinity_cpu_count=4,
    )

    assert profile.cpu_count == 4
    assert profile.memory_limit_bytes is None
    assert profile.memory_current_bytes is None


def test_falls_back_to_affinity_and_host_cpu_count_when_cgroups_are_unavailable(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert detect_resources(
        cgroup_root=tmp_path,
        host_cpu_count=6,
        affinity_cpu_count=3,
    ).cpu_count == 3

    def unavailable_affinity(_: int) -> set[int]:
        raise OSError("affinity is unavailable")

    monkeypatch.setattr("orinoco.resources.os.sched_getaffinity", unavailable_affinity)
    assert detect_resources(
        cgroup_root=tmp_path,
        host_cpu_count=6,
        affinity_cpu_count=None,
    ).cpu_count == 6


def test_ai_threads_auto_reserves_one_cpu_and_override_remains_bounded() -> None:
    profile = detect_resources(host_cpu_count=6, affinity_cpu_count=4, cgroup_root=Path("/nonexistent"))
    assert resolve_ai_threads(profile, configured="0") == 3
    assert resolve_ai_threads(profile, configured="2") == 2
    # An explicit administrator setting may use the full detected allocation.
    assert resolve_ai_threads(profile, configured="8") == 4


def test_ai_threads_auto_keeps_one_thread_on_single_cpu_container() -> None:
    profile = detect_resources(host_cpu_count=1, affinity_cpu_count=1, cgroup_root=Path("/nonexistent"))
    assert resolve_ai_threads(profile, configured="0") == 1


@pytest.mark.parametrize("value", ["", "-1", "65", "auto", "1.5"])
def test_ai_threads_rejects_invalid_values(value: str) -> None:
    profile = detect_resources(host_cpu_count=4, affinity_cpu_count=4, cgroup_root=Path("/nonexistent"))
    with pytest.raises(ValueError, match="AI_THREADS"):
        resolve_ai_threads(profile, configured=value)


def test_detects_nested_cgroup_v2_memory_limit_from_process_membership(tmp_path: Path) -> None:
    cgroup_root = tmp_path / "cgroup-root"
    cgroup_root.mkdir()
    _write(cgroup_root, "memory.max", "max")
    _write(cgroup_root, "memory.current", "999999")
    mountpoint = tmp_path / "mounted-cgroup2"
    nested = mountpoint / "tenant" / "orinoco"
    _write(nested, "memory.max", str(6 * 1024**3))
    _write(nested, "memory.current", str(2 * 1024**3))
    proc_cgroup = tmp_path / "proc-cgroup"
    proc_cgroup.write_text("0::/tenant/orinoco\n", encoding="ascii")
    mountinfo = tmp_path / "mountinfo"
    mountinfo.write_text(
        f"29 23 0:26 / {mountpoint} rw,nosuid - cgroup2 cgroup rw\n",
        encoding="ascii",
    )

    profile = detect_resources(
        cgroup_root=cgroup_root,
        host_cpu_count=4,
        affinity_cpu_count=4,
        proc_cgroup_path=proc_cgroup,
        mountinfo_path=mountinfo,
    )

    assert profile.memory_limit_bytes == 6 * 1024**3
    assert profile.memory_current_bytes == 2 * 1024**3
    assert profile.memory_available_bytes == 4 * 1024**3


def test_detects_nested_cgroup_v1_memory_controller_mount(tmp_path: Path) -> None:
    cgroup_root = tmp_path / "cgroup-root"
    cgroup_root.mkdir()
    mountpoint = tmp_path / "mounted-memory"
    nested = mountpoint / "slice" / "orinoco"
    _write(nested, "memory.limit_in_bytes", str(6 * 1024**3))
    _write(nested, "memory.usage_in_bytes", str(1536 * 1024**2))
    proc_cgroup = tmp_path / "proc-cgroup"
    proc_cgroup.write_text("5:cpu,memory:/slice/orinoco\n", encoding="ascii")
    mountinfo = tmp_path / "mountinfo"
    mountinfo.write_text(
        f"30 23 0:28 / {mountpoint} rw,nosuid - cgroup cgroup rw,memory\n",
        encoding="ascii",
    )

    profile = detect_resources(
        cgroup_root=cgroup_root,
        host_cpu_count=4,
        affinity_cpu_count=4,
        proc_cgroup_path=proc_cgroup,
        mountinfo_path=mountinfo,
    )

    assert profile.memory_limit_bytes == 6 * 1024**3
    assert profile.memory_current_bytes == 1536 * 1024**2
    assert profile.memory_available_bytes == (6 * 1024**3) - (1536 * 1024**2)



def test_reads_cgroup_v2_cpu_usage_counter(tmp_path: Path) -> None:
    _write(tmp_path, "cpu.stat", "usage_usec 1234567\nuser_usec 900000\nsystem_usec 334567\n")
    assert read_cpu_usage_usec(tmp_path) == 1234567


def test_reads_cgroup_v1_cpuacct_nanoseconds_as_microseconds(tmp_path: Path) -> None:
    _write(tmp_path, "cpuacct/cpuacct.usage", "9876543210")
    assert read_cpu_usage_usec(tmp_path) == 9876543


def test_cpu_usage_counter_is_unknown_when_missing_or_malformed(tmp_path: Path) -> None:
    assert read_cpu_usage_usec(
        tmp_path,
        proc_cgroup_path=tmp_path / "missing-proc-cgroup",
        mountinfo_path=tmp_path / "missing-mountinfo",
    ) is None
    _write(tmp_path, "cpu.stat", "usage_usec invalid\n")
    assert read_cpu_usage_usec(
        tmp_path,
        proc_cgroup_path=tmp_path / "missing-proc-cgroup",
        mountinfo_path=tmp_path / "missing-mountinfo",
    ) is None



def test_cpu_capacity_preserves_fractional_cgroup_quota(tmp_path: Path) -> None:
    _write(tmp_path, "cpu.max", "150000 100000")
    assert get_cpu_capacity(
        tmp_path,
        host_cpu_count=8,
        affinity_cpu_count=8,
    ) == 1.5



def test_reads_nested_cgroup_v2_cpu_accounting_and_quota(tmp_path: Path) -> None:
    cgroup_root = tmp_path / "cgroup-root"
    cgroup_root.mkdir()
    mountpoint = tmp_path / "mounted-cgroup2"
    nested = mountpoint / "tenant" / "orinoco"
    _write(nested, "cpu.stat", "usage_usec 7654321\n")
    _write(nested, "cpu.max", "150000 100000")
    proc_cgroup = tmp_path / "proc-cgroup"
    proc_cgroup.write_text("0::/tenant/orinoco\n", encoding="ascii")
    mountinfo = tmp_path / "mountinfo"
    mountinfo.write_text(
        f"29 23 0:26 / {mountpoint} rw,nosuid - cgroup2 cgroup rw\n",
        encoding="ascii",
    )

    assert read_cpu_usage_usec(
        cgroup_root, proc_cgroup_path=proc_cgroup, mountinfo_path=mountinfo
    ) == 7654321
    assert get_cpu_capacity(
        cgroup_root,
        host_cpu_count=8,
        affinity_cpu_count=8,
        proc_cgroup_path=proc_cgroup,
        mountinfo_path=mountinfo,
    ) == 1.5


def test_reads_separate_nested_cgroup_v1_cpu_and_cpuacct_mounts(tmp_path: Path) -> None:
    cgroup_root = tmp_path / "cgroup-root"
    cgroup_root.mkdir()
    cpu_mount = tmp_path / "mounted-cpu"
    acct_mount = tmp_path / "mounted-cpuacct"
    _write(cpu_mount / "slice" / "orinoco", "cpu.cfs_quota_us", "250000")
    _write(cpu_mount / "slice" / "orinoco", "cpu.cfs_period_us", "100000")
    _write(acct_mount / "slice" / "orinoco", "cpuacct.usage", "9876543210")
    proc_cgroup = tmp_path / "proc-cgroup"
    proc_cgroup.write_text("2:cpu,cpuacct:/slice/orinoco\n", encoding="ascii")
    mountinfo = tmp_path / "mountinfo"
    mountinfo.write_text(
        f"30 23 0:28 / {cpu_mount} rw,nosuid - cgroup cgroup rw,cpu\n"
        f"31 23 0:29 / {acct_mount} rw,nosuid - cgroup cgroup rw,cpuacct\n",
        encoding="ascii",
    )

    assert read_cpu_usage_usec(
        cgroup_root, proc_cgroup_path=proc_cgroup, mountinfo_path=mountinfo
    ) == 9876543
    assert get_cpu_capacity(
        cgroup_root,
        host_cpu_count=8,
        affinity_cpu_count=8,
        proc_cgroup_path=proc_cgroup,
        mountinfo_path=mountinfo,
    ) == 2.5
