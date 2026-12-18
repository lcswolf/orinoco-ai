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



def test_business_knowledge_settings_validate_public_https_urls():
    from orinoco.admin.settings_catalog import SETTINGS, validate_setting_value

    definitions = {item.key: item for item in SETTINGS}
    assert validate_setting_value(
        definitions["business.website_url"], "https://www.example.org/"
    ) == "https://www.example.org"
    assert validate_setting_value(
        definitions["business.whmcs_url"], "https://billing.example.org/whmcs"
    ) == "https://billing.example.org/whmcs"
    assert validate_setting_value(definitions["business.website_url"], "") == ""
    for key, value in (
        ("business.website_url", "http://example.org"),
        ("business.website_url", "https://user:password@example.org"),
        ("business.website_url", "https://example.org/?token=secret"),
        ("business.whmcs_url", "https://example.org:8443"),
        ("business.whmcs_url", "https://example.org:invalid"),
    ):
        with pytest.raises(ValueError, match="HTTPS"):
            validate_setting_value(definitions[key], value)



def test_business_website_page_limit_is_bounded():
    from orinoco.admin.settings_catalog import SETTINGS, validate_setting_value

    definition = next(item for item in SETTINGS if item.key == "business.website_max_pages")
    assert validate_setting_value(definition, 20) == 20
    assert validate_setting_value(definition, 1) == 1
    with pytest.raises(ValueError):
        validate_setting_value(definition, 21)
    with pytest.raises(ValueError):
        validate_setting_value(definition, 0)



def test_business_knowledge_and_sales_settings_are_opt_in_and_cache_ttl_is_bounded():
    from orinoco.admin.settings_catalog import SETTINGS, validate_setting_value

    definitions = {item.key: item for item in SETTINGS}
    assert definitions["modules.business_knowledge"].default is False
    assert definitions["modules.sales_assistant"].default is False
    ttl = definitions["business.catalogue_cache_ttl_minutes"]
    assert ttl.default == 5
    assert validate_setting_value(ttl, 1) == 1
    assert validate_setting_value(ttl, 30) == 30
    with pytest.raises(ValueError):
        validate_setting_value(ttl, 0)
    with pytest.raises(ValueError):
        validate_setting_value(ttl, 31)


def test_maximum_reasoning_effort_setting_is_bounded_and_defaults_conservatively():
    from orinoco.admin.settings_catalog import SETTINGS, validate_setting_value

    definitions = {item.key: item for item in SETTINGS}
    effort = definitions["ai.reasoning_max_effort"]
    assert effort.default == "deep"
    assert effort.environment_name == "ORINOCO_AI_REASONING_MAX_EFFORT"
    assert effort.choices == ("quick", "standard", "deep", "expert")
    for value in effort.choices:
        assert validate_setting_value(effort, value) == value
    with pytest.raises(ValueError):
        validate_setting_value(effort, "unlimited")
