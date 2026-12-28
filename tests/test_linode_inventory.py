from __future__ import annotations

import httpx
import pytest

from orinoco.infrastructure.linode import LinodeInventoryClient, LinodeInventoryError


class MockResponse:
    def __init__(self, payload, status_code=200):
        self.payload = payload
        self.status_code = status_code

    def raise_for_status(self):
        if self.status_code >= 400:
            raise httpx.HTTPStatusError("failure", request=httpx.Request("GET", "https://example.test"), response=httpx.Response(self.status_code))

    def json(self):
        return self.payload


class MockClient:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def test_linode_inventory_maps_instance_specs_ips_and_stable_identity():
    client = MockClient([MockResponse({
        "data": [{
            "id": 12345, "label": "orinoco-test", "status": "running",
            "ipv4": ["192.0.2.10", "192.0.2.11"], "ipv6": "2001:db8::1/128",
            "region": "gb-lon", "type": "g6-standard-2", "image": "linode/ubuntu24.04",
            "specs": {"vcpus": 2, "memory": 4096, "disk": 80000},
        }],
        "page": 1, "pages": 1, "results": 1,
    })])
    adapter = LinodeInventoryClient(api_token="read-only-secret", account_ref="new-linode-account", http_client=client)

    servers = adapter.list_servers()

    assert len(servers) == 1
    server = servers[0]
    assert server.stable_key == "akamai-cloud:new-linode-account:12345"
    assert server.region == "gb-lon"
    assert server.public_ips == ("192.0.2.10", "192.0.2.11", "2001:db8::1")
    assert server.cpu_count == 2
    assert server.memory_bytes == 4096 * 1024**2
    assert server.disk_bytes == 80000 * 1024**2
    assert server.os_name == "linode/ubuntu24.04"
    assert client.calls[0][1]["headers"]["Authorization"] == "Bearer read-only-secret"
    assert client.calls[0][1]["params"] == {"page": 1, "page_size": 100}


def test_linode_inventory_follows_page_count():
    client = MockClient([
        MockResponse({"data": [], "page": 1, "pages": 2, "results": 0}),
        MockResponse({"data": [], "page": 2, "pages": 2, "results": 0}),
    ])
    adapter = LinodeInventoryClient(api_token="secret", account_ref="account", http_client=client)

    assert adapter.list_servers() == ()
    assert [call[1]["params"]["page"] for call in client.calls] == [1, 2]


def test_linode_inventory_rejects_bad_payload_and_pagination():
    client = MockClient([MockResponse({"data": [], "page": 1, "pages": "many"})])
    adapter = LinodeInventoryClient(api_token="secret", account_ref="account", http_client=client)
    with pytest.raises(LinodeInventoryError, match="pagination"):
        adapter.list_servers()

    client = MockClient([MockResponse({"unexpected": []})])
    adapter = LinodeInventoryClient(api_token="secret", account_ref="account", http_client=client)
    with pytest.raises(LinodeInventoryError, match="invalid"):
        adapter.list_servers()


def test_linode_inventory_sanitises_auth_and_transport_errors():
    client = MockClient([httpx.ConnectError("token should not leak")])
    adapter = LinodeInventoryClient(api_token="token should not leak", account_ref="account", http_client=client)
    with pytest.raises(LinodeInventoryError) as error:
        adapter.list_servers()
    assert "token should not leak" not in str(error.value)
