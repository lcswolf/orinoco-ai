"""Container-aware load inputs for the hosting monitoring scheduler."""

from types import SimpleNamespace


def test_load_ratio_uses_effective_container_cpu_count(monkeypatch):
    import orinoco.hosting_monitoring_worker as worker

    monkeypatch.setattr(worker.os, "getloadavg", lambda: (3.0, 2.0, 1.0))
    monkeypatch.setattr(
        worker,
        "get_resource_profile",
        lambda: SimpleNamespace(cpu_count=2),
    )

    # A host may expose many more CPUs than the VPS/container allocation.
    # Three runnable tasks on two allocated CPUs must be treated as pressure.
    assert worker._load_ratio() == 1.5


def test_load_ratio_is_bounded_when_host_load_is_extreme(monkeypatch):
    import orinoco.hosting_monitoring_worker as worker

    monkeypatch.setattr(worker.os, "getloadavg", lambda: (1000.0, 900.0, 800.0))
    monkeypatch.setattr(
        worker,
        "get_resource_profile",
        lambda: SimpleNamespace(cpu_count=1),
    )

    assert worker._load_ratio() == 8.0
