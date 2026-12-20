"""Provider-neutral supplier inventory contracts.

These types contain inventory metadata only. They do not make API requests,
store credentials, execute remote commands, or perform lifecycle actions.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from ipaddress import ip_address
import re


class SupplierProvider(StrEnum):
    LEASEWEB = "leaseweb"
    ONEPROVIDER = "oneprovider"


class SupplierCapability(StrEnum):
    INVENTORY_READ = "inventory_read"
    SERVER_DETAILS_READ = "server_details_read"
    POWER_ACTIONS = "power_actions"
    OS_REINSTALL = "os_reinstall"
    RESIZE = "resize"
    REMOTE_CONSOLE = "remote_console"
    PROVISION = "provision"


@dataclass(frozen=True, slots=True)
class SupplierCapabilities:
    """Capabilities verified for one connected account, not assumed from docs."""

    provider: SupplierProvider | str
    account_ref: str
    available: frozenset[SupplierCapability] = frozenset()
    checked_at: str | None = None

    def __post_init__(self) -> None:
        _provider_key(self.provider)
        _required_text(self.account_ref, "account_ref")
        if not isinstance(self.available, frozenset) or any(
            not isinstance(item, SupplierCapability) for item in self.available
        ):
            raise ValueError("available must be a frozenset of SupplierCapability values.")
        if self.checked_at is not None:
            _required_text(self.checked_at, "checked_at")

    def supports(self, capability: SupplierCapability) -> bool:
        return capability in self.available


@dataclass(frozen=True, slots=True)
class SupplierServer:
    """Sanitised inventory record for a supplier-owned machine."""

    provider: SupplierProvider
    account_ref: str
    service_id: str
    name: str
    status: str
    hostname: str | None = None
    public_ips: tuple[str, ...] = ()
    region: str | None = None
    product: str | None = None
    cpu_count: int | None = None
    memory_bytes: int | None = None
    disk_bytes: int | None = None
    os_name: str | None = None
    os_version: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.provider, SupplierProvider):
            raise ValueError("provider must be a supported SupplierProvider.")
        _required_text(self.account_ref, "account_ref")
        _required_text(self.service_id, "service_id")
        _required_text(self.name, "name")
        _required_text(self.status, "status")
        for field_name in ("hostname", "region", "product", "os_name", "os_version"):
            value = getattr(self, field_name)
            if value is not None:
                _required_text(value, field_name)
        if not isinstance(self.public_ips, tuple):
            raise ValueError("public_ips must be a tuple of strings.")
        for address in self.public_ips:
            _required_text(address, "public_ips entry")
            try:
                ip_address(address)
            except ValueError as exc:
                raise ValueError("public_ips entries must be valid IP addresses.") from exc
        for field_name in ("cpu_count", "memory_bytes", "disk_bytes"):
            value = getattr(self, field_name)
            if value is not None and (
                isinstance(value, bool) or not isinstance(value, int) or value <= 0
            ):
                raise ValueError(f"{field_name} must be a positive integer when supplied.")

    @property
    def stable_key(self) -> str:
        """Stable identity; IP address and hostname are intentionally not used."""
        return f"{_provider_key(self.provider)}:{self.account_ref}:{self.service_id}"


def _required_text(value: str, field_name: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} must be a non-empty string.")


def _provider_key(value: SupplierProvider | str) -> str:
    """Return a stable provider slug while allowing third-party adapters."""
    raw = value.value if isinstance(value, SupplierProvider) else value
    if not isinstance(raw, str) or not re.fullmatch(r"[a-z][a-z0-9-]{1,62}", raw):
        raise ValueError("provider must be a supported provider enum or a lowercase provider slug.")
    return raw
