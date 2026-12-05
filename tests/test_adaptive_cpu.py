"""Tests for cgroup CPU sampling and adaptive inference thread selection."""

from pathlib import Path

import pytest

from orinoco.adaptive_cpu import AdaptiveCpuController, CpuSample, read_cpu_usage_seconds


def _write(root: Path, relative: str, value: str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value, encoding="ascii")


def test_reads_cgroup_v2_cpu_usage(tmp_path: Path) -> None:
    _write(tmp_path, "cpu.stat", "usage_usec 2500000\nnr_periods 10\n")
    assert read_cpu_usage_seconds(tmp_path) == 2.5


def test_reads_cgroup_v1_cpu_usage(tmp_path: Path) -> None:
    _write(tmp_path, "cpuacct/cpuacct.usage", "3500000000")
    assert read_cpu_usage_seconds(tmp_path) == 3.5


def test_missing_or_invalid_cpu_usage_is_unavailable(tmp_path: Path) -> None:
    assert read_cpu_usage_seconds(tmp_path) is None
    _write(tmp_path, "cpu.stat", "usage_usec not-a-number\n")
    assert read_cpu_usage_seconds(tmp_path) is None


def test_auto_mode_scales_up_after_three_low_pressure_samples(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    import orinoco.adaptive_cpu as adaptive

    controller = AdaptiveCpuController(4, mode="auto", cgroup_root=tmp_path)
    assert controller.threads == 3
    monkeypatch.setattr(adaptive, "read_cpu_usage_seconds", lambda _: 3.0)
    monkeypatch.setattr(adaptive.time, "monotonic", lambda: 1.0)
    sample = CpuSample(0.0, 0.0)

    assert controller.finish_request(sample) == 3
    assert controller.finish_request(sample) == 3
    assert controller.finish_request(sample) == 4


def test_auto_mode_scales_down_after_three_high_pressure_samples(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    import orinoco.adaptive_cpu as adaptive

    controller = AdaptiveCpuController(4, mode="auto", cgroup_root=tmp_path)
    controller.threads = 4
    monkeypatch.setattr(adaptive, "read_cpu_usage_seconds", lambda _: 4.0)
    monkeypatch.setattr(adaptive.time, "monotonic", lambda: 1.0)
    sample = CpuSample(0.0, 0.0)

    assert controller.finish_request(sample) == 4
    assert controller.finish_request(sample) == 4
    assert controller.finish_request(sample) == 3


def test_sustained_high_cpu_pressure_triggers_one_warning_until_recovered(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    import orinoco.adaptive_cpu as adaptive

    controller = AdaptiveCpuController(4, mode="conservative", cgroup_root=tmp_path)
    readings = iter([4.0, 8.0, 12.0, 16.0, 20.0, 21.0, 22.0])
    monkeypatch.setattr(adaptive, "read_cpu_usage_seconds", lambda _: next(readings))
    monkeypatch.setattr(adaptive.time, "monotonic", lambda: 1.0)
    sample = CpuSample(0.0, 0.0)

    controller.finish_request(sample)
    assert controller.consume_high_cpu_warning() is False
    controller.finish_request(sample)
    assert controller.consume_high_cpu_warning() is True
    controller.finish_request(sample)
    assert controller.consume_high_cpu_warning() is False


def test_medium_cpu_sample_breaks_high_cpu_consecutive_streak(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    import orinoco.adaptive_cpu as adaptive

    controller = AdaptiveCpuController(4, mode="conservative", cgroup_root=tmp_path)
    readings = iter([4.0, 7.4, 11.4, 15.4])
    monkeypatch.setattr(adaptive, "read_cpu_usage_seconds", lambda _: next(readings))
    monkeypatch.setattr(adaptive.time, "monotonic", lambda: 1.0)
    samples = [CpuSample(0.0, 0.0), CpuSample(4.0, 0.0), CpuSample(7.4, 0.0), CpuSample(11.4, 0.0)]

    controller.finish_request(samples[0])  # 100%
    controller.finish_request(samples[1])  # 85%, breaks the streak
    assert controller.consume_high_cpu_warning() is False
    controller.finish_request(samples[2])  # 100%, first high sample
    assert controller.consume_high_cpu_warning() is False
    controller.finish_request(samples[3])  # 100%, second consecutive high sample
    assert controller.consume_high_cpu_warning() is True


def test_manual_override_is_fixed_and_bounded() -> None:
    controller = AdaptiveCpuController(4, configured_threads="2", mode="performance")
    assert controller.threads == 2
    assert controller.automatic is False


def test_conservative_mode_never_uses_the_reserved_cpu() -> None:
    controller = AdaptiveCpuController(4, mode="conservative")
    assert controller.threads == 3
    assert controller.maximum_threads == 3
    assert controller.automatic is False


def test_single_cpu_auto_mode_stays_at_one_thread() -> None:
    controller = AdaptiveCpuController(1, mode="auto")
    assert controller.threads == 1
    assert controller.maximum_threads == 1


@pytest.mark.parametrize("mode", ["invalid", "AUTO!", ""])
def test_invalid_cpu_mode_falls_back_to_conservative(mode: str) -> None:
    controller = AdaptiveCpuController(4, mode=mode)
    assert controller.mode == "conservative"
    assert controller.threads == 3


def test_shared_controller_preserves_state_for_same_runtime_configuration():
    from orinoco.adaptive_cpu import get_shared_adaptive_cpu_controller

    get_shared_adaptive_cpu_controller.cache_clear()
    try:
        first = get_shared_adaptive_cpu_controller(4, "0", "auto")
        first.threads = 2
        second = get_shared_adaptive_cpu_controller(4, "0", "auto")
        different_policy = get_shared_adaptive_cpu_controller(4, "2", "auto")

        assert second is first
        assert second.threads == 2
        assert different_policy is not first
        assert different_policy.threads == 2
    finally:
        get_shared_adaptive_cpu_controller.cache_clear()

