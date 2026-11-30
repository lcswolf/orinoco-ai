"""Explicit registry for built-in game-server adapters.

There is deliberately no dynamic module import or third-party entry-point
loading: an adapter must be part of the reviewed application source.
"""

from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Iterable, Mapping

from orinoco.game_servers.contracts import AdapterCapabilities, GameServerAdapter


@dataclass(frozen=True, slots=True)
class AdapterSpec:
    """Safe metadata describing a reviewed adapter and its capabilities."""

    adapter_id: str
    display_name: str
    games: tuple[str, ...]
    protocols: tuple[str, ...]
    capabilities: AdapterCapabilities = AdapterCapabilities()
    optional: bool = True
    enabled_by_default: bool = False

    def __post_init__(self) -> None:
        if not self.adapter_id or len(self.adapter_id) > 64:
            raise ValueError("A valid adapter identifier is required.")
        if not self.display_name or len(self.display_name) > 100:
            raise ValueError("A valid adapter display name is required.")
        if not self.games or any(not item or len(item) > 64 for item in self.games):
            raise ValueError("At least one valid game identifier is required.")
        if not self.protocols or any(not item or len(item) > 64 for item in self.protocols):
            raise ValueError("At least one valid protocol identifier is required.")
        if self.enabled_by_default and self.optional:
            raise ValueError("Optional adapters must remain disabled by default.")


class AdapterRegistry:
    """In-memory registry of explicitly constructed, reviewed adapters."""

    def __init__(self, adapters: Iterable[GameServerAdapter] = ()) -> None:
        entries: dict[str, GameServerAdapter] = {}
        for adapter in adapters:
            spec = adapter.spec
            if spec.adapter_id in entries:
                raise ValueError("Duplicate game-server adapter identifier.")
            entries[spec.adapter_id] = adapter
        self._adapters: Mapping[str, GameServerAdapter] = MappingProxyType(entries)

    def get(self, adapter_id: str) -> GameServerAdapter | None:
        return self._adapters.get(adapter_id)

    def list_specs(self) -> tuple[AdapterSpec, ...]:
        return tuple(adapter.spec for adapter in self._adapters.values())

    def supports_game(self, game: str) -> tuple[AdapterSpec, ...]:
        return tuple(spec for spec in self.list_specs() if game in spec.games)
