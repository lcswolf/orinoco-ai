"""Tests for the provider-neutral game-server adapter contracts."""

from datetime import datetime, timezone

import pytest

from orinoco.game_servers import (
    AdapterCapabilities,
    AdapterRegistry,
    AdapterSpec,
    ServerReference,
    ServerStatus,
)


def test_server_reference_requires_customer_scope_and_bounded_identifiers():
    with pytest.raises(ValueError):
        ServerReference(customer_id=0, server_id="srv-1", game="minecraft_java")
    with pytest.raises(ValueError):
        ServerReference(customer_id=7, server_id="", game="minecraft_java")


def test_status_rejects_impossible_player_counts_and_oversized_details():
    checked = datetime.now(timezone.utc)
    with pytest.raises(ValueError):
        ServerStatus("test", "srv-1", "online", checked, players_online=11, players_max=10)
    with pytest.raises(ValueError):
        ServerStatus("test", "srv-1", "online", checked, details={str(i): i for i in range(33)})


def test_capabilities_are_read_only_unless_write_actions_explicitly_enabled():
    assert AdapterCapabilities().read_only is True
    assert AdapterCapabilities(status=True, player_list=True).read_only is True
    assert AdapterCapabilities(write_actions=True).read_only is False


class FakeAdapter:
    spec = AdapterSpec(
        adapter_id="fake_query",
        display_name="Fake query adapter",
        games=("minecraft_java",),
        protocols=("test",),
        capabilities=AdapterCapabilities(status=True),
    )

    async def get_status(self, server: ServerReference) -> ServerStatus:
        return ServerStatus(self.spec.adapter_id, server.server_id, "online", datetime.now(timezone.utc))


def test_registry_only_exposes_explicitly_registered_adapters():
    adapter = FakeAdapter()
    registry = AdapterRegistry([adapter])
    assert registry.get("fake_query") is adapter
    assert registry.get("unregistered") is None
    assert registry.supports_game("minecraft_java") == (adapter.spec,)
    assert registry.supports_game("rust") == ()


def test_registry_rejects_duplicate_adapter_ids():
    with pytest.raises(ValueError, match="Duplicate"):
        AdapterRegistry([FakeAdapter(), FakeAdapter()])


def test_optional_adapter_cannot_be_enabled_by_default():
    with pytest.raises(ValueError, match="disabled by default"):
        AdapterSpec(
            adapter_id="unsafe-default",
            display_name="Unsafe default",
            games=("rust",),
            protocols=("source-rcon",),
            optional=True,
            enabled_by_default=True,
        )
