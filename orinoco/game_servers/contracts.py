"""Provider-neutral, customer-scoped contracts for game-server adapters.

Adapters receive opaque server references, never customer-supplied hostnames or
ports. Connection details are resolved by the owning provider integration.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Mapping, Protocol, runtime_checkable


@dataclass(frozen=True, slots=True)
class ServerReference:
    """An opaque reference to a server already authorised for one customer."""

    customer_id: int
    server_id: str
    game: str

    def __post_init__(self) -> None:
        if self.customer_id <= 0:
            raise ValueError("A valid customer scope is required.")
        if not self.server_id or len(self.server_id) > 128:
            raise ValueError("A valid server reference is required.")
        if not self.game or len(self.game) > 64:
            raise ValueError("A valid game identifier is required.")


@dataclass(frozen=True, slots=True)
class AdapterCapabilities:
    """Explicit capabilities; all potentially mutating features default off."""

    status: bool = False
    player_list: bool = False
    read_console: bool = False
    write_actions: bool = False

    @property
    def read_only(self) -> bool:
        return not self.write_actions


@dataclass(frozen=True, slots=True)
class ServerStatus:
    """Small, provider-neutral status response safe for assistant consumption."""

    adapter_id: str
    server_id: str
    state: str
    checked_at: datetime
    players_online: int | None = None
    players_max: int | None = None
    map_name: str | None = None
    version: str | None = None
    details: Mapping[str, str | int | float | bool | None] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.adapter_id or len(self.adapter_id) > 64:
            raise ValueError("A valid adapter identifier is required.")
        if not self.server_id or len(self.server_id) > 128:
            raise ValueError("A valid server identifier is required.")
        if not self.state or len(self.state) > 32:
            raise ValueError("A valid server state is required.")
        if self.version is not None and (
            not isinstance(self.version, str)
            or not self.version.strip()
            or len(self.version) > 64
            or any(ord(char) < 32 for char in self.version)
        ):
            raise ValueError("A reported server version must be bounded printable text.")
        for count in (self.players_online, self.players_max):
            if count is not None and count < 0:
                raise ValueError("Player counts cannot be negative.")
        if self.players_online is not None and self.players_max is not None:
            if self.players_online > self.players_max:
                raise ValueError("Online players cannot exceed the maximum player count.")
        if len(self.details) > 32:
            raise ValueError("Too many provider detail fields.")


@runtime_checkable
class GameServerAdapter(Protocol):
    """Interface implemented by a concrete, optional game-server adapter.

    Implementations must enforce customer ownership again when resolving the
    opaque reference. They must not accept arbitrary commands or endpoints.
    """

    @property
    def spec(self) -> "AdapterSpec": ...

    async def get_status(self, server: ServerReference) -> ServerStatus:
        """Return a bounded status response for an already-authorised server."""
        ...
