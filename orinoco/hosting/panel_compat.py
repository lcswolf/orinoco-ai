"""Panel-version compatibility and capability policy.

This module classifies a verified Panel version. It does not probe endpoints,
infer permissions, or perform HTTP requests. Callers must separately verify
credentials and endpoint permissions before enabling an operation.
"""
from __future__ import annotations

from dataclasses import dataclass
import re


_VERSION_RE = re.compile(
    r"^v?(?P<major>0|[1-9][0-9]*)\.(?P<minor>0|[1-9][0-9]*)\."
    r"(?P<patch>0|[1-9][0-9]*)(?P<suffix>[-+][0-9A-Za-z.-]+)?$"
)


@dataclass(frozen=True, slots=True, order=True)
class PanelVersion:
    major: int
    minor: int
    patch: int
    suffix: str = ""

    @classmethod
    def parse(cls, value: object) -> "PanelVersion":
        if not isinstance(value, str) or len(value) > 64:
            raise ValueError("Panel version must be a short semantic version string.")
        match = _VERSION_RE.fullmatch(value.strip())
        if not match:
            raise ValueError("Panel version is missing or not a supported semantic version.")
        components = tuple(int(match.group(name)) for name in ("major", "minor", "patch"))
        if any(component > 2_147_483_647 for component in components):
            raise ValueError("Panel version components exceed the supported numeric range.")
        return cls(*components, match.group("suffix") or "")

    @property
    def family(self) -> str:
        if self.major == 1:
            return "1.x"
        if self.major == 2:
            return "2.x"
        return "unsupported"


@dataclass(frozen=True, slots=True)
class PanelCapabilities:
    """Version-derived API families; not a statement that a key has permission."""

    version_family: str
    client_api: bool
    application_api: bool
    admin_api: bool
    legacy_nests: bool
    tags: bool
    egg_catalogue_family: str | None
    admin_api_credential: str | None
    supported: bool
    reason: str


def capabilities_for(version: PanelVersion | str) -> PanelCapabilities:
    """Return conservative API-family capabilities for a known Panel release."""
    parsed = PanelVersion.parse(version) if isinstance(version, str) else version
    if not isinstance(parsed, PanelVersion):
        raise TypeError("version must be a PanelVersion or semantic version string")

    if parsed.major == 1:
        return PanelCapabilities(
            version_family="1.x",
            client_api=True,
            application_api=True,
            admin_api=False,
            legacy_nests=True,
            tags=False,
            egg_catalogue_family="application_nests",
            admin_api_credential=None,
            supported=True,
            reason="Panel 1.x uses the Client and Application API families for the audited integration.",
        )
    if parsed.major == 2:
        return PanelCapabilities(
            version_family="2.x",
            client_api=True,
            application_api=True,
            admin_api=True,
            legacy_nests=False,
            tags=True,
            egg_catalogue_family="admin_tags",
            admin_api_credential="root_client_api_key",
            supported=True,
            reason=(
                "Panel 2.x introduces a separate Admin API for administrative "
                "resources; its root Client API credential is distinct from the "
                "operator Application API credential."
            ),
        )
    return PanelCapabilities(
        version_family="unsupported",
        client_api=False,
        application_api=False,
        admin_api=False,
        legacy_nests=False,
        tags=False,
        egg_catalogue_family=None,
        admin_api_credential=None,
        supported=False,
        reason="This Panel major version has not been qualified by Orinoco.",
    )


def require_capability(capabilities: PanelCapabilities, name: str) -> None:
    """Fail closed when a feature is not supported by the detected Panel family."""
    if not isinstance(name, str) or name not in {
        "client_api", "application_api", "admin_api",
        "legacy_nests", "tags",
    }:
        raise ValueError("Unknown Panel capability.")
    if not capabilities.supported or not getattr(capabilities, name):
        raise RuntimeError(
            f"The detected Panel version does not support the {name} capability."
        )
