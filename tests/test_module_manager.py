"""Tests for the trusted built-in module registry and lifecycle manager."""

import asyncio

import pytest

from orinoco.modules import (
    CORE_MODULE_ID,
    ModuleDefinition,
    ModuleManager,
    ModuleManifest,
    ModuleState,
)


async def _noop(_context) -> None:
    return None


def _definition(module_id: str, *, requires: tuple[str, ...] = (), enabled: bool = False,
                start=_noop, stop=None) -> ModuleDefinition:
    return ModuleDefinition(
        ModuleManifest(
            module_id=module_id,
            name=module_id.title(),
            version="1.0.0",
            requires=requires,
            default_enabled=enabled,
        ),
        start=start,
        stop=stop,
    )


def _manager(*definitions: ModuleDefinition) -> ModuleManager:
    return ModuleManager((_definition(CORE_MODULE_ID, enabled=True), *definitions))


def test_core_is_mandatory_and_cannot_be_disabled() -> None:
    with pytest.raises(ValueError, match="mandatory core"):
        ModuleManager((_definition("discord"),))
    manager = _manager(_definition("discord"))
    with pytest.raises(ValueError, match="Core cannot be disabled"):
        manager.resolve({CORE_MODULE_ID: False})


def test_resolve_is_deterministic_and_dependency_first() -> None:
    manager = _manager(
        _definition("discord", requires=("knowledge",), enabled=True),
        _definition("knowledge", enabled=True),
        _definition("voice"),
    )
    assert manager.resolve() == ("core", "knowledge", "discord")


def test_resolve_rejects_missing_disabled_and_cyclic_dependencies() -> None:
    missing = _manager(_definition("discord", requires=("unknown",), enabled=True))
    with pytest.raises(ValueError, match="missing module"):
        missing.resolve()

    disabled = _manager(
        _definition("discord", requires=("knowledge",), enabled=True),
        _definition("knowledge"),
    )
    with pytest.raises(ValueError, match="disabled module"):
        disabled.resolve()

    cyclic = _manager(
        _definition("alpha", requires=("beta",), enabled=True),
        _definition("beta", requires=("alpha",), enabled=True),
    )
    with pytest.raises(ValueError, match="cycle"):
        cyclic.resolve()


def test_partial_start_failure_cleans_up_and_does_not_block_unrelated_modules() -> None:
    cleaned: list[str] = []

    async def broken(context) -> None:
        context.add_cleanup(lambda: cleaned.append("released"))
        raise RuntimeError("sensitive provider detail")

    manager = _manager(
        _definition("broken", enabled=True, start=broken),
        _definition("dependent", requires=("broken",), enabled=True),
        _definition("independent", enabled=True),
    )
    states = asyncio.run(manager.start_all())
    assert cleaned == ["released"]
    assert states["broken"] == ModuleState.ERROR
    assert states["dependent"] == ModuleState.ERROR
    assert states["independent"] == ModuleState.RUNNING
    assert states["core"] == ModuleState.RUNNING
    with pytest.raises(RuntimeError, match="failed optional modules"):
        asyncio.run(manager.start_all())


def test_shutdown_runs_in_reverse_dependency_order_and_cleans_resources() -> None:
    events: list[str] = []

    async def start(context) -> None:
        context.add_cleanup(lambda: events.append("cleanup-child"))

    async def stop(_context) -> None:
        events.append("stop-child")

    manager = _manager(
        _definition("child", requires=("core",), enabled=True, start=start, stop=stop),
    )
    asyncio.run(manager.start_all())
    states = asyncio.run(manager.stop_all())
    assert events == ["stop-child", "cleanup-child"]
    assert states["child"] == ModuleState.DISABLED
    assert states["core"] == ModuleState.RUNNING


def test_manifest_rejects_invalid_and_duplicate_dependencies() -> None:
    with pytest.raises(ValueError, match="Invalid module ID"):
        ModuleManifest("Bad ID", "Bad", "1")
    with pytest.raises(ValueError, match="unique"):
        ModuleManifest("discord", "Discord", "1", requires=("core", "core"))


def test_resolve_rejects_non_boolean_desired_states() -> None:
    manager = _manager(_definition("discord"))
    for invalid in ("false", 0, 1, None, [], {}):
        with pytest.raises(ValueError, match="must be boolean"):
            manager.resolve({"discord": invalid})


def test_start_all_rejects_repeated_start_without_replacing_cleanup_context() -> None:
    cleaned: list[str] = []

    async def start(context) -> None:
        context.add_cleanup(lambda: cleaned.append("released"))

    manager = _manager(_definition("discord", enabled=True, start=start))
    asyncio.run(manager.start_all())
    with pytest.raises(RuntimeError, match="already active"):
        asyncio.run(manager.start_all())
    assert cleaned == []

    asyncio.run(manager.stop_all())
    assert cleaned == ["released"]

    # Core remains active as the host, but optional modules can be started again.
    asyncio.run(manager.start_all())
    assert manager.states["discord"] == ModuleState.RUNNING
    asyncio.run(manager.stop_all())
    assert cleaned == ["released", "released"]
