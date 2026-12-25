from __future__ import annotations

import hashlib
import httpx
import pytest

from orinoco.infrastructure.ovhcloud import (
    OVHcloudDedicatedInventoryClient,
    OVHcloudInventoryError,
)


class MockResponse:
    def __init__(self, payload, status_code=200):
        self.payload = payload
        self.status_code = status_code

    def raise_for_status(self):
        if self.status_code >= 400:
            raise httpx.HTTPStatusError(
                "failure",
                request=httpx.Request("GET", "https://example.test"),
                response=httpx.Response(self.status_code),
            )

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


def test_ovhcloud_dedicated_inventory_signs_gets_and_maps_server():
    client = MockClient([
        MockResponse(1700000000),
        MockResponse(["ns123456.ip-1-2-3.eu"]),
        MockResponse(1700000001),
        MockResponse({
            "state": "ok", "ip": "192.0.2.45", "commercialRange": "ADVANCE-2",
            "datacenter": "GRA", "os": "ubuntu",
        }),
    ])
    adapter = OVHcloudDedicatedInventoryClient(
        application_key="app-key", application_secret="app-secret",
        consumer_key="consumer-key", account_ref="ovh-account",
        region="eu", http_client=client,
    )

    servers = adapter.list_servers()

    assert len(servers) == 1
    server = servers[0]
    assert server.stable_key == "ovhcloud:ovh-account:ns123456.ip-1-2-3.eu"
    assert server.public_ips == ("192.0.2.45",)
    assert server.product == "ADVANCE-2"
    assert server.region == "GRA"
    assert server.os_name == "ubuntu"
    assert client.calls[1][1]["headers"]["X-Ovh-Application"] == "app-key"
    expected = "$1$" + hashlib.sha1(
        b"app-secret+consumer-key+GET+https://eu.api.ovh.com/1.0/dedicated/server++1700000000"
    ).hexdigest()
    assert client.calls[1][1]["headers"]["X-Ovh-Signature"] == expected
    assert all(call[1].get("method", "GET") == "GET" for call in client.calls)


def test_ovhcloud_uses_region_endpoint_and_encodes_service_identifier():
    client = MockClient([
        MockResponse(1700000000), MockResponse(["server/name"]),
        MockResponse(1700000001), MockResponse({"state": "ok"}),
    ])
    adapter = OVHcloudDedicatedInventoryClient(
        application_key="ak", application_secret="as", consumer_key="ck",
        account_ref="account", region="us", http_client=client,
    )

    adapter.list_servers()

    assert client.calls[0][0] == "https://api.us.ovhcloud.com/1.0/auth/time"
    assert client.calls[2][0] == "https://api.us.ovhcloud.com/1.0/auth/time"
    assert client.calls[3][0].endswith("/dedicated/server/server%2Fname")


def test_ovhcloud_rejects_invalid_credentials_region_and_inventory():
    with pytest.raises(ValueError, match="region"):
        OVHcloudDedicatedInventoryClient(
            application_key="ak", application_secret="as", consumer_key="ck",
            account_ref="account", region="unknown",
        )
    client = MockClient([MockResponse(1700000000), MockResponse({"unexpected": "object"})])
    adapter = OVHcloudDedicatedInventoryClient(
        application_key="ak", application_secret="as", consumer_key="ck",
        account_ref="account", http_client=client,
    )
    with pytest.raises(OVHcloudInventoryError, match="invalid"):
        adapter.list_servers()


def test_ovhcloud_sanitises_http_errors_and_never_echoes_secrets():
    client = MockClient([httpx.ConnectError("app-secret consumer-key")])
    adapter = OVHcloudDedicatedInventoryClient(
        application_key="app-key", application_secret="app-secret",
        consumer_key="consumer-key", account_ref="account", http_client=client,
    )
    with pytest.raises(OVHcloudInventoryError) as error:
        adapter.list_servers()
    assert "app-secret" not in str(error.value)
    assert "consumer-key" not in str(error.value)
