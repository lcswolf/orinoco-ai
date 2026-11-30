"""Tests for safe, customer-scoped Pterodactyl allocation metadata."""

import asyncio

import pytest

from orinoco.hosting import pterodactyl


def test_allocations_return_only_bounded_ip_literals_and_valid_ports(monkeypatch):
    async def request(_origin, _token, endpoint):
        assert endpoint == "/api/client/servers/abc123"
        return {
            "attributes": {
                "relationships": {
                    "allocations": {
                        "data": [
                            {"attributes": {"ip": "203.0.113.8", "port": 25565, "is_default": True}},
                            {"attributes": {"ip": "2001:db8::1", "port": 19132, "is_default": False}},
                            {"attributes": {"ip": "game.example.test", "port": 25565}},
                            {"attributes": {"ip": "127.0.0.1", "port": 25565}},
                            {"attributes": {"ip": "198.51.100.4", "port": True}},
                            {"attributes": {"ip": "198.51.100.5", "port": 70000}},
                        ]
                    }
                }
            }
        }

    monkeypatch.setattr(pterodactyl, "_request_json", request)
    result = asyncio.run(
        pterodactyl.get_server_allocations(
            "https://panel.example.test", "ptlc_test", "abc123"
        )
    )

    assert result == [
        {
            "ip": "203.0.113.8",
            "port": 25565,
            "is_default": True,
            "operator_approval_required": True,
        },
        {
            "ip": "2001:db8::1",
            "port": 19132,
            "is_default": False,
            "operator_approval_required": True,
        },
        {
            "ip": "127.0.0.1",
            "port": 25565,
            "is_default": False,
            "operator_approval_required": True,
        },
    ]


@pytest.mark.parametrize("identifier", ["../account", "bad/id", "", "x" * 65])
def test_allocation_lookup_rejects_untrusted_server_identifiers(identifier):
    async def unexpected(*_args):
        raise AssertionError("Invalid identifiers must be rejected before API access")

    original = pterodactyl._request_json
    pterodactyl._request_json = unexpected
    try:
        with pytest.raises(pterodactyl.PterodactylError):
            asyncio.run(
                pterodactyl.get_server_allocations(
                    "https://panel.example.test", "ptlc_test", identifier
                )
            )
    finally:
        pterodactyl._request_json = original


def test_allocation_lookup_rejects_missing_relationship_data(monkeypatch):
    async def request(*_args):
        return {"attributes": {"relationships": {}}}

    monkeypatch.setattr(pterodactyl, "_request_json", request)
    with pytest.raises(pterodactyl.PterodactylError, match="allocation data"):
        asyncio.run(
            pterodactyl.get_server_allocations(
                "https://panel.example.test", "ptlc_test", "abc123"
            )
        )
