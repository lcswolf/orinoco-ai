"""Tests for persistent, non-secret administrator application settings."""

import pytest

from orinoco.db import (
    create_user,
    get_application_settings,
    initialise_database,
    update_application_settings,
)


def test_application_settings_round_trip_and_update_atomically(tmp_path) -> None:
    database = tmp_path / "settings.sqlite3"
    initialise_database(database)
    admin = create_user(
        "settingsadmin",
        "a-long-admin-password-123",
        role="admin",
        database_path=database,
    )

    saved = update_application_settings(
        {"ai.context": 4096, "features.discord": True},
        updated_by_user_id=admin.id,
        database_path=database,
    )

    assert saved == {"ai.context": 4096, "features.discord": True}
    assert get_application_settings(database_path=database) == saved
    updated = update_application_settings(
        {"ai.context": 2048},
        updated_by_user_id=admin.id,
        database_path=database,
    )
    assert updated == {"ai.context": 2048}
    assert get_application_settings(database_path=database) == {
        "ai.context": 2048,
        "features.discord": True,
    }


def test_application_settings_reject_invalid_keys_and_non_json_values(tmp_path) -> None:
    database = tmp_path / "settings.sqlite3"
    initialise_database(database)

    with pytest.raises(ValueError, match="name is invalid"):
        update_application_settings({"../secret": "no"}, database_path=database)
    with pytest.raises(ValueError, match="valid JSON"):
        update_application_settings({"ai.context": float("nan")}, database_path=database)
    with pytest.raises(ValueError, match="At least one"):
        update_application_settings({}, database_path=database)


def test_application_settings_reject_non_admin_actor(tmp_path) -> None:
    database = tmp_path / "settings.sqlite3"
    initialise_database(database)
    user = create_user(
        "settingsuser",
        "a-long-user-password-456",
        database_path=database,
    )

    with pytest.raises(ValueError, match="active administrator"):
        update_application_settings(
            {"features.discord": True},
            updated_by_user_id=user.id,
            database_path=database,
        )
    assert get_application_settings(database_path=database) == {}
