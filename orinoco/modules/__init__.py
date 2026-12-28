"""Trusted built-in feature module lifecycle primitives.

The manager is deliberately not wired into application startup yet. Existing
features are migrated only after their lifecycle and isolation tests are ready.
"""

from orinoco.modules.manager import (
    CORE_MODULE_ID,
    ModuleContext,
    ModuleDefinition,
    ModuleManager,
    ModuleManifest,
    ModuleState,
)

__all__ = [
    "CORE_MODULE_ID",
    "ModuleContext",
    "ModuleDefinition",
    "ModuleManager",
    "ModuleManifest",
    "ModuleState",
]
