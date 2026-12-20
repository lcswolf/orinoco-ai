from __future__ import annotations

import httpx
import pytest

from orinoco.infrastructure.leaseweb import (
    LeasewebInventoryClient,
    LeasewebInventoryError,
)


def _response_page(request: httpx.Request, servers: list[dict], total: int = 1):
    return httpx.Response(
        200,
        json={
            "_metadata": {"limit": 100, "offset": 0, "totalCount": total},
            "servers": servers,
        },
        request=request,
    )


def test_leaseweb_inventory_maps_documented_list_fields_and_auth_header():
    seen = []

    def handler(request: httpx.Request):
        seen.append(request)
        return _response_page(
            request,
            [{
                "id": "srv-123",
                "contract": {"deliveryStatus": "ACTIVE", "reference": "game-node"},
                "location": {"site": "AMS-01"},
                "networkInterfaces": {"public": {"ip": "192.0.2.10"}},
            }],
        )

    http = httpx.Client(transport=httpx.MockTransport(handler))
    client = LeasewebInventoryClient(api_key="test-secret", account_ref="leaseweb-main", http_client=http)
    try:
        servers = client.list_servers()
    finally:
        http.close()

    assert len(servers) == 1
    server = servers[0]
    assert server.stable_key == "leaseweb:leaseweb-main:srv-123"
    assert server.name == "game-node"
    assert server.status == "ACTIVE"
    assert server.region == "AMS-01"
    assert server.public_ips == ("192.0.2.10",)
    assert seen[0].headers["X-LSW-Auth"] == "test-secret"
    assert seen[0].url.path == "/bareMetals/v2/servers"


def test_leaseweb_inventory_paginates_using_documented_metadata():
    requested_offsets = []

    def handler(request: httpx.Request):
        offset = int(request.url.params["offset"])
        requested_offsets.append(offset)
        if offset == 0:
            servers = [{"id": str(i), "contract": {}, "location": {}, "networkInterfaces": {}} for i in range(100)]
            return _response_page(request, servers, total=101)
        return _response_page(
            request,
            [{"id": "last", "contract": {}, "location": {}, "networkInterfaces": {}}],
            total=101,
        )

    http = httpx.Client(transport=httpx.MockTransport(handler))
    client = LeasewebInventoryClient(api_key="test-secret", account_ref="primary", http_client=http)
    try:
        servers = client.list_servers()
    finally:
        http.close()

    assert len(servers) == 101
    assert requested_offsets == [0, 100]


@pytest.mark.parametrize(
    "payload",
    [[], {"items": []}, {"servers": "not-a-list"}],
)
def test_leaseweb_inventory_rejects_unexpected_response_shape(payload):
    def handler(request: httpx.Request):
        return httpx.Response(200, json=payload, request=request)

    http = httpx.Client(transport=httpx.MockTransport(handler))
    client = LeasewebInventoryClient(api_key="test-secret", account_ref="primary", http_client=http)
    try:
        with pytest.raises(LeasewebInventoryError, match="invalid server inventory"):
            client.list_servers()
    finally:
        http.close()


def test_leaseweb_inventory_does_not_expose_http_error_body_or_key():
    def handler(request: httpx.Request):
        return httpx.Response(403, text="private supplier response", request=request)

    http = httpx.Client(transport=httpx.MockTransport(handler))
    client = LeasewebInventoryClient(api_key="top-secret", account_ref="primary", http_client=http)
    try:
        with pytest.raises(LeasewebInventoryError) as error:
            client.list_servers()
    finally:
        http.close()

    assert "top-secret" not in str(error.value)
    assert "private supplier response" not in str(error.value)
