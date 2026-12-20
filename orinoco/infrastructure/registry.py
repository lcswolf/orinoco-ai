"""Registry for interchangeable supplier API adapters.

Adapters translate provider-specific APIs into the shared inventory contract.
The registry intentionally exposes inventory reads only; privileged lifecycle
operations require separate, explicit workflows and are not part of this API.
"""
from __future__ import annotations

import re
from typing import Protocol, runtime_checkable

from .suppliers import SupplierServer


@runtime_checkable
class SupplierAdapter(Protocol):
    """Minimum interface every supplier inventory adapter must implement."""

    @property
    def provider_id(self) -> str:
        """Unique lowercase supplier slug, e.g. 'leaseweb'."""
        ...

    def list_servers(self) -> tuple[SupplierServer, ...]:
        """Return sanitised inventory records for the configured account."""
        ...


class SupplierAdapterRegistry:
    """In-memory registry with strict IDs and duplicate-registration protection."""

    def __init__(self) -> None:
        self._adapters: dict[str, SupplierAdapter] = {}

    def register(self, adapter: SupplierAdapter) -> None:
        provider_id = getattr(adapter, "provider_id", None)
        if not isinstance(provider_id, str) or not re.fullmatch(
            r"[a-z][a-z0-9-]{1,62}", provider_id
        ):
            raise ValueError("supplier adapter provider_id must be a lowercase provider slug.")
        if not isinstance(adapter, SupplierAdapter):
            raise TypeError("supplier adapter does not implement the inventory interface.")
        if provider_id in self._adapters:
            raise ValueError(f"supplier adapter '{provider_id}' is already registered.")
        self._adapters[provider_id] = adapter

    def get(self, provider_id: str) -> SupplierAdapter:
        try:
            return self._adapters[provider_id]
        except KeyError:
            raise KeyError(f"no supplier adapter registered for '{provider_id}'.") from None

    def provider_ids(self) -> tuple[str, ...]:
        return tuple(sorted(self._adapters))
