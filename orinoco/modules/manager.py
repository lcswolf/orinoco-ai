"""Small lifecycle manager for statically registered, trusted built-in modules."""

from __future__ import annotations

import inspect
import re
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Awaitable, Callable, Mapping

CORE_MODULE_ID = "core"
_MODULE_ID = re.compile(r"^[a-z][a-z0-9_]{1,63}$")
Cleanup = Callable[[], object | Awaitable[object]]
Lifecycle = Callable[["ModuleContext"], object | Awaitable[object]]


class ModuleState(StrEnum):
    """Observed state of a module in the current process."""

    DISABLED = "disabled"
    STARTING = "starting"
    RUNNING = "running"
    STOPPING = "stopping"
    ERROR = "error"


@dataclass(frozen=True, slots=True)
class ModuleManifest:
    """Non-secret metadata and dependency declarations for trusted code."""

    module_id: str
    name: str
    version: str
    requires: tuple[str, ...] = ()
    default_enabled: bool = False

    def __post_init__(self) -> None:
        if not _MODULE_ID.fullmatch(self.module_id):
            raise ValueError("Invalid module ID.")
        if not self.name.strip() or len(self.name) > 100:
            raise ValueError("Module name must contain 1 to 100 characters.")
        if not self.version.strip() or len(self.version) > 40:
            raise ValueError("Module version must contain 1 to 40 characters.")
        if len(set(self.requires)) != len(self.requires):
            raise ValueError("Module dependencies must be unique.")
        if self.module_id in self.requires:
            raise ValueError("A module cannot depend on itself.")
        if any(not _MODULE_ID.fullmatch(item) for item in self.requires):
            raise ValueError("Invalid dependency module ID.")
        if self.module_id == CORE_MODULE_ID and not self.default_enabled:
            raise ValueError("Orinoco Core cannot be disabled.")


@dataclass(slots=True)
class ModuleContext:
    """Per-module lifecycle scope; resources register cleanup as they are acquired."""

    module_id: str
    _cleanups: list[Cleanup] = field(default_factory=list, repr=False)

    def add_cleanup(self, cleanup: Cleanup) -> None:
        """Register cleanup immediately after acquiring a resource."""
        if not callable(cleanup):
            raise TypeError("Cleanup must be callable.")
        self._cleanups.append(cleanup)

    async def cleanup(self) -> list[Exception]:
        """Release acquired resources in reverse order, collecting safe failures."""
        errors: list[Exception] = []
        while self._cleanups:
            callback = self._cleanups.pop()
            try:
                result = callback()
                if inspect.isawaitable(result):
                    await result
            except Exception as exc:  # cleanup must continue after one resource fails
                errors.append(exc)
        return errors


@dataclass(frozen=True, slots=True)
class ModuleDefinition:
    """A statically trusted module and its optional lifecycle callbacks."""

    manifest: ModuleManifest
    start: Lifecycle
    stop: Lifecycle | None = None


class ModuleManager:
    """Resolve and supervise built-in module lifecycles without dynamic imports."""

    def __init__(self, definitions: tuple[ModuleDefinition, ...]) -> None:
        self._definitions: dict[str, ModuleDefinition] = {}
        self._contexts: dict[str, ModuleContext] = {}
        self._states: dict[str, ModuleState] = {}
        for definition in definitions:
            module_id = definition.manifest.module_id
            if module_id in self._definitions:
                raise ValueError(f"Duplicate module ID: {module_id}")
            self._definitions[module_id] = definition
            self._states[module_id] = ModuleState.DISABLED
        if CORE_MODULE_ID not in self._definitions:
            raise ValueError("The mandatory core module must be registered.")

    @property
    def states(self) -> Mapping[str, ModuleState]:
        """Return a read-only snapshot of observed process states."""
        return dict(self._states)

    def resolve(self, enabled: Mapping[str, bool] | None = None) -> tuple[str, ...]:
        """Return deterministic dependency-first order for the desired module set."""
        desired = {
            module_id: definition.manifest.default_enabled
            for module_id, definition in self._definitions.items()
        }
        if enabled is not None:
            if not isinstance(enabled, Mapping):
                raise TypeError("Enabled module settings must be a mapping.")
            unknown = set(enabled) - set(self._definitions)
            if unknown:
                raise ValueError(f"Unknown module ID: {sorted(unknown)[0]}")
            invalid = [key for key, value in enabled.items() if not isinstance(value, bool)]
            if invalid:
                raise ValueError(f"Enabled state for module {sorted(invalid)[0]} must be boolean.")
            desired.update(enabled)
        if not desired.get(CORE_MODULE_ID, False):
            raise ValueError("Orinoco Core cannot be disabled.")

        selected = {key for key, value in desired.items() if value}
        for module_id in selected:
            missing = set(self._definitions[module_id].manifest.requires) - set(self._definitions)
            if missing:
                raise ValueError(
                    f"Module {module_id} requires missing module {sorted(missing)[0]}."
                )
            disabled = set(self._definitions[module_id].manifest.requires) - selected
            if disabled:
                raise ValueError(
                    f"Module {module_id} requires disabled module {sorted(disabled)[0]}."
                )

        ordered: list[str] = []
        temporary: set[str] = set()
        permanent: set[str] = set()

        def visit(module_id: str) -> None:
            if module_id in permanent:
                return
            if module_id in temporary:
                raise ValueError("Module dependency cycle detected.")
            temporary.add(module_id)
            for dependency in sorted(self._definitions[module_id].manifest.requires):
                if dependency in selected:
                    visit(dependency)
            temporary.remove(module_id)
            permanent.add(module_id)
            ordered.append(module_id)

        for module_id in sorted(selected):
            visit(module_id)
        return tuple(ordered)

    async def start_all(self, enabled: Mapping[str, bool] | None = None) -> Mapping[str, ModuleState]:
        """Start enabled modules; roll back partial starts and isolate unrelated failures."""
        if any(
            module_id != CORE_MODULE_ID and state != ModuleState.DISABLED
            for module_id, state in self._states.items()
        ):
            raise RuntimeError(
                "Module manager already active or has failed optional modules; stop cleanly or "
                "reconstruct the manager after an error before starting again."
            )
        order = self.resolve(enabled)
        failed: set[str] = set()
        for module_id in order:
            definition = self._definitions[module_id]
            if set(definition.manifest.requires) & failed:
                self._states[module_id] = ModuleState.ERROR
                failed.add(module_id)
                continue

            context = ModuleContext(module_id)
            self._contexts[module_id] = context
            self._states[module_id] = ModuleState.STARTING
            try:
                result = definition.start(context)
                if inspect.isawaitable(result):
                    await result
            except Exception:
                await context.cleanup()
                self._contexts.pop(module_id, None)
                self._states[module_id] = ModuleState.ERROR
                failed.add(module_id)
            else:
                self._states[module_id] = ModuleState.RUNNING
        for module_id in self._definitions:
            if module_id not in order:
                self._states[module_id] = ModuleState.DISABLED
        return self.states

    async def stop_all(self) -> Mapping[str, ModuleState]:
        """Stop running modules in reverse dependency order with resource cleanup."""
        # Core is the host that owns this manager, not an optional lifecycle
        # participant. The process may shut down, but Core is never disabled.
        running = {
            key for key, value in self._states.items()
            if value == ModuleState.RUNNING and key != CORE_MODULE_ID
        }
        order = self._resolve_running_order(running)
        for module_id in reversed(order):
            self._states[module_id] = ModuleState.STOPPING
            definition = self._definitions[module_id]
            context = self._contexts.get(module_id)
            try:
                if definition.stop is not None and context is not None:
                    result = definition.stop(context)
                    if inspect.isawaitable(result):
                        await result
            except Exception:
                self._states[module_id] = ModuleState.ERROR
            finally:
                if context is not None:
                    errors = await context.cleanup()
                    if errors:
                        self._states[module_id] = ModuleState.ERROR
                self._contexts.pop(module_id, None)
                if self._states[module_id] != ModuleState.ERROR:
                    self._states[module_id] = ModuleState.DISABLED
        return self.states

    def _resolve_running_order(self, running: set[str]) -> tuple[str, ...]:
        """Resolve the already-running subset without consulting desired settings."""
        ordered: list[str] = []
        visited: set[str] = set()

        def visit(module_id: str) -> None:
            if module_id in visited:
                return
            visited.add(module_id)
            for dependency in sorted(self._definitions[module_id].manifest.requires):
                if dependency in running:
                    visit(dependency)
            ordered.append(module_id)

        for module_id in sorted(running):
            visit(module_id)
        return tuple(ordered)
