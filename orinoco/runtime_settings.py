"""Process-startup snapshot of administrator-managed application settings.

Persisted values override legacy environment variables only after a process restart.
Environment values remain the migration fallback for existing installations.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from orinoco.admin.settings_catalog import SETTINGS, validate_setting_value
from orinoco.db import get_application_settings, get_database_path

_active_settings: dict[str, object] | None = None


def _environment_value(setting: Any) -> object:
    raw = os.environ.get(setting.environment_name)
    if raw is None:
        return setting.default
    if setting.kind == "boolean":
        return raw.strip().lower() in {"1", "true", "yes", "on"}
    if setting.kind == "integer":
        try:
            return int(raw)
        except ValueError:
            return setting.default
    return raw.strip()


def load_runtime_settings(*, database_path=None) -> dict[str, object]:
    """Load and validate one immutable-in-process settings snapshot for this process."""
    global _active_settings
    selected_database_path = Path(database_path) if database_path is not None else get_database_path()
    if selected_database_path.exists():
        stored = get_application_settings(database_path=selected_database_path)
    else:
        stored = {}
    active: dict[str, object] = {}
    for setting in SETTINGS:
        raw_environment = _environment_value(setting)
        try:
            fallback = validate_setting_value(setting, raw_environment)
        except ValueError:
            fallback = (
                raw_environment.strip()
                if setting.key.startswith("backups.s3_") and isinstance(raw_environment, str)
                else setting.default
            )
        selected = stored.get(setting.key, fallback)
        try:
            active[setting.key] = validate_setting_value(setting, selected)
        except ValueError:
            # Preserve malformed legacy S3 destination strings so backup upload
            # fails visibly instead of silently skipping an intended off-site copy.
            if setting.key.startswith("backups.s3_") and isinstance(selected, str):
                active[setting.key] = selected.strip()
            else:
                # A damaged or obsolete stored value must never prevent Orinoco starting.
                active[setting.key] = fallback
    _active_settings = active
    return dict(active)


def get_runtime_setting(key: str) -> object:
    """Return one setting from the startup snapshot, lazily loading it for worker processes."""
    global _active_settings
    if _active_settings is None:
        load_runtime_settings()
    if key not in _active_settings:
        raise KeyError(key)
    return _active_settings[key]


def runtime_settings_loaded() -> bool:
    """Expose only whether this process has loaded its settings snapshot."""
    return _active_settings is not None


def reset_runtime_settings() -> None:
    """Reset the in-process snapshot for isolated tests."""
    global _active_settings
    _active_settings = None
