from __future__ import annotations

import httpx
import pytest

from orinoco.infrastructure.hetzner import (
    HetznerCloudInventoryClient,
    HetznerInventoryError,
    HetznerRobotInventoryClient,
)


class MockResponse:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code

    def raise_for_status(self):
        if self.status_code >= 400:
            raise httpx.HTTPStatusError("failure", request=httpx.Request("GET", "https://example.test"), response=httpx.Response(self.status_code))

    def json(self):
        return self._payload


class MockClient:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        result = self.responses.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


def test_hetzner_cloud_inventory_normalises_server_and_project_identity():
    client = MockClient([MockResponse({
        "servers": [{
            "id": 123, "name": "game-cloud-1", "status": "running",
            "public_net": {"ipv4": {"ip": "192.0.2.10"}, "ipv6": {"ip": "2001:db8::1"}},
            "datacenter": {"name": "fsn1-dc14"},
            "server_type": {"name": "cx32", "cores": 4, "memory": 8, "disk": 80},
            "image": {"os_flavor": "ubuntu", "os_version": "24.04"},
        }],
        "meta": {"pagination": {"next_page": None}},
    })])
    adapter = HetznerCloudInventoryClient(api_token="secret", account_ref="project-1", http_client=client)

    servers = adapter.list_servers()

    assert len(servers) == 1
    server = servers[0]
    assert server.stable_key == "hetzner-cloud:project-1:123"
    assert server.public_ips == ("192.0.2.10", "2001:db8::1")
    assert server.cpu_count == 4
    assert server.memory_bytes == 8 * 1024**3
    assert server.disk_bytes == 80 * 1024**3
    assert server.os_name == "ubuntu"
    assert client.calls[0][1]["headers"]["Authorization"] == "Bearer secret"
    assert client.calls[0][1]["params"] == {"page": 1, "per_page": 50}


def test_hetzner_cloud_follows_documented_next_page_metadata():
    client = MockClient([
        MockResponse({"servers": [], "meta": {"pagination": {"next_page": 2}}}),
        MockResponse({"servers": [], "meta": {"pagination": {"next_page": None}}}),
    ])
    adapter = HetznerCloudInventoryClient(api_token="secret", account_ref="project", http_client=client)

    assert adapter.list_servers() == ()
    assert [call[1]["params"]["page"] for call in client.calls] == [1, 2]


def test_hetzner_cloud_rejects_invalid_pagination_and_hides_errors():
    client = MockClient([MockResponse({"servers": [], "meta": {"pagination": {"next_page": 1}}})])
    adapter = HetznerCloudInventoryClient(api_token="do-not-leak", account_ref="project", http_client=client)
    with pytest.raises(HetznerInventoryError, match="pagination"):
        adapter.list_servers()

    failing = MockClient([httpx.ConnectError("secret do-not-leak")])
    adapter = HetznerCloudInventoryClient(api_token="do-not-leak", account_ref="project", http_client=failing)
    with pytest.raises(HetznerInventoryError) as error:
        adapter.list_servers()
    assert "do-not-leak" not in str(error.value)


def test_hetzner_robot_inventory_uses_basic_auth_and_maps_server():
    client = MockClient([MockResponse([{"server": {
        "server_number": 987, "server_name": "dedicated-1", "product": "AX102",
        "dc": "FSN1-DC10", "status": "ready", "server_ip": "192.0.2.20",
        "ip": ["192.0.2.20", "192.0.2.21"],
    }}])])
    adapter = HetznerRobotInventoryClient(username="api-user", password="secret", account_ref="robot-account", http_client=client)

    servers = adapter.list_servers()

    assert servers[0].stable_key == "hetzner-robot:robot-account:987"
    assert servers[0].public_ips == ("192.0.2.20", "192.0.2.21")
    assert servers[0].region == "FSN1-DC10"
    assert servers[0].product == "AX102"
    assert client.calls[0][1]["auth"] == ("api-user", "secret")


def test_hetzner_robot_rejects_bad_envelope_and_sanitises_auth_failure():
    adapter = HetznerRobotInventoryClient(username="user", password="password", account_ref="account", http_client=MockClient([MockResponse({"server": {}})]))
    with pytest.raises(HetznerInventoryError, match="invalid server inventory response"):
        adapter.list_servers()

    failing = MockClient([httpx.ConnectError("password leaked")])
    adapter = HetznerRobotInventoryClient(username="user", password="password", account_ref="account", http_client=failing)
    with pytest.raises(HetznerInventoryError) as error:
        adapter.list_servers()
    assert "password" not in str(error.value)
