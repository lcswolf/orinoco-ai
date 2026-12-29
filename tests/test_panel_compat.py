"""Tests for conservative Panel API compatibility classification."""
import pytest

from orinoco.hosting.panel_compat import (
    PanelVersion, capabilities_for, require_capability,
)


@pytest.mark.parametrize("value,expected", [
    ("1.13.0", "1.x"),
    ("v1.12.5", "1.x"),
    ("2.0.0", "2.x"),
    ("v2.0.1", "2.x"),
])
def test_panel_version_family(value, expected):
    assert PanelVersion.parse(value).family == expected
    assert capabilities_for(value).version_family == expected


@pytest.mark.parametrize("value", [
    "", "latest", "1.13", "2", "2.0.0.0", "v2.0.0/../../x",
    "999999999999999999999.0.0",
])
def test_invalid_or_unbounded_versions_are_rejected(value):
    with pytest.raises(ValueError):
        PanelVersion.parse(value)


def test_panel_1x_uses_legacy_nest_catalogue_family():
    caps = capabilities_for("1.13.0")
    assert caps.client_api is True
    assert caps.application_api is True
    assert caps.admin_api is False
    assert caps.legacy_nests is True
    assert caps.tags is False
    assert caps.egg_catalogue_family == "application_nests"
    assert caps.admin_api_credential is None


def test_panel_2x_uses_separate_admin_api_and_root_client_credential():
    caps = capabilities_for("2.0.0")
    assert caps.client_api is True
    assert caps.application_api is True
    assert caps.admin_api is True
    assert caps.legacy_nests is False
    assert caps.tags is True
    assert caps.egg_catalogue_family == "admin_tags"
    assert caps.admin_api_credential == "root_client_api_key"


def test_unknown_major_fails_closed():
    caps = capabilities_for("3.0.0")
    assert caps.supported is False
    assert caps.egg_catalogue_family is None
    with pytest.raises(RuntimeError):
        require_capability(caps, "admin_api")


def test_version_support_does_not_imply_permission():
    caps = capabilities_for("2.0.0")
    # Capability classification says which API family exists, not whether a
    # particular configured key is authorised to call it.
    assert caps.admin_api is True
    assert caps.admin_api_credential == "root_client_api_key"


def test_unknown_capability_name_is_rejected():
    with pytest.raises(ValueError):
        require_capability(capabilities_for("2.0.0"), "shell")
