"""Tests for the restricted Pterodactyl Application API identity adapter."""
import asyncio
import json

from orinoco.hosting import application_api, pterodactyl


def test_client_api_identity_is_read_from_authenticated_account(monkeypatch):
    async def fake_request(origin, token, endpoint):
        assert origin == "https://panel.example.test"
        assert token == "ptlc_customer_key_value"
        assert endpoint == "/api/client/account"
        return {"attributes": {"id": 123, "username": "WaynePanel"}}

    monkeypatch.setattr(pterodactyl, "_request_json", fake_request)
    identity = asyncio.run(pterodactyl.get_client_account("https://panel.example.test", "ptlc_customer_key_value"))
    assert identity == {"id": "123", "username": "waynepanel"}


def test_client_api_identity_rejects_application_key_before_network_call(monkeypatch):
    async def unexpected_request(*_args):
        raise AssertionError("An Application API key must not be sent to the Client API")

    monkeypatch.setattr(pterodactyl, "_request_json", unexpected_request)
    try:
        asyncio.run(pterodactyl.get_client_account(
            "https://panel.example.test", "ptla_operator_key_value"
        ))
    except pterodactyl.PterodactylAuthenticationError as exc:
        assert "ptlc_" in str(exc)
    else:
        raise AssertionError("An Application API key must be rejected by the Client API adapter")


def test_client_api_identity_rejects_malformed_account_payload(monkeypatch):
    async def fake_request(_origin, _token, _endpoint):
        return {"attributes": {"id": "not-an-id", "username": "WaynePanel"}}

    monkeypatch.setattr(pterodactyl, "_request_json", fake_request)
    try:
        asyncio.run(pterodactyl.get_client_account("https://panel.example.test", "ptlc_customer_key_value"))
    except pterodactyl.PterodactylError:
        pass
    else:
        raise AssertionError("Malformed Panel identity should be rejected")


def test_application_api_identity_check_uses_only_fixed_user_read(monkeypatch):
    calls = []

    class FakeResponse:
        status_code = 200
        is_redirect = False
        headers = {}

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def aiter_bytes(self):
            yield json.dumps({"attributes": {"id": 123, "username": "WaynePanel"}}).encode()

    class FakeClient:
        def __init__(self, **kwargs):
            calls.append(("client", kwargs))

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        def stream(self, method, url, *, headers):
            calls.append((method, url, headers))
            return FakeResponse()

    monkeypatch.setattr(application_api, "get_operator_secret", lambda _name: "ptla_operator_secret_value")
    monkeypatch.setattr(application_api, "configured_panel_origin", lambda: "https://panel.example.test")
    monkeypatch.setattr(application_api.httpx, "AsyncClient", FakeClient)

    verified = asyncio.run(application_api.verify_application_user_identity("123", "waynepanel"))
    assert verified is True
    request = next(item for item in calls if item[0] == "GET")
    assert request[1] == "https://panel.example.test/api/application/users/123"
    assert request[2]["Authorization"] == "Bearer ptla_operator_secret_value"


def test_application_api_rejects_client_key_before_network_call(monkeypatch):
    monkeypatch.setattr(
        application_api, "get_operator_secret", lambda _name: "ptlc_customer_key_value"
    )
    try:
        asyncio.run(application_api.verify_application_user_identity("123", "waynepanel"))
    except application_api.ApplicationAPIConfigurationError as exc:
        assert "ptla_" in str(exc)
    else:
        raise AssertionError("A Client API key must not be accepted as the operator Application API key")


def test_application_api_identity_check_rejects_username_mismatch(monkeypatch):
    class FakeResponse:
        status_code = 200
        is_redirect = False
        headers = {}

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def aiter_bytes(self):
            yield b'{"attributes":{"id":123,"username":"someoneelse"}}'

    class FakeClient:
        def __init__(self, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        def stream(self, *_args, **_kwargs):
            return FakeResponse()

    monkeypatch.setattr(application_api, "get_operator_secret", lambda _name: "ptla_operator_secret_value")
    monkeypatch.setattr(application_api, "configured_panel_origin", lambda: "https://panel.example.test")
    monkeypatch.setattr(application_api.httpx, "AsyncClient", FakeClient)

    verified = asyncio.run(application_api.verify_application_user_identity("123", "waynepanel"))
    assert verified is False

def test_application_api_missing_operator_key_is_a_configuration_error(monkeypatch):
    monkeypatch.setattr(application_api, "get_operator_secret", lambda _name: None)

    try:
        asyncio.run(application_api.verify_application_user_identity("123", "waynepanel"))
    except application_api.ApplicationAPIConfigurationError:
        pass
    else:
        raise AssertionError("A missing operator key must be classified as an administrator configuration error")


def test_application_api_rejected_operator_key_is_a_configuration_error(monkeypatch):
    class FakeResponse:
        status_code = 403
        is_redirect = False
        headers = {}

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

    class FakeClient:
        def __init__(self, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        def stream(self, *_args, **_kwargs):
            return FakeResponse()

    monkeypatch.setattr(application_api, "get_operator_secret", lambda _name: "ptla_operator_secret_value")
    monkeypatch.setattr(application_api, "configured_panel_origin", lambda: "https://panel.example.test")
    monkeypatch.setattr(application_api.httpx, "AsyncClient", FakeClient)

    try:
        asyncio.run(application_api.verify_application_user_identity("123", "waynepanel"))
    except application_api.ApplicationAPIConfigurationError:
        pass
    else:
        raise AssertionError("A rejected operator key must be classified as an administrator configuration error")

def test_operator_panel_url_failure_is_classified_as_configuration_error(monkeypatch):
    def invalid_panel_url():
        raise RuntimeError("invalid operator setting")

    monkeypatch.setattr(application_api, "configured_panel_origin", invalid_panel_url)

    try:
        application_api.configured_operator_panel_origin()
    except application_api.ApplicationAPIConfigurationError:
        pass
    else:
        raise AssertionError("An invalid operator Panel URL must be classified as a configuration error")

def test_client_api_authentication_failure_has_a_distinct_error(monkeypatch):
    class FakeResponse:
        status_code = 401
        is_redirect = False
        headers = {}

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

    class FakeClient:
        def __init__(self, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        def stream(self, *_args, **_kwargs):
            return FakeResponse()

    monkeypatch.setattr(pterodactyl.httpx, "AsyncClient", FakeClient)

    try:
        asyncio.run(pterodactyl._request_json(
            "https://panel.example.test", "ptlc-invalid", "/api/client/account"
        ))
    except pterodactyl.PterodactylAuthenticationError:
        pass
    else:
        raise AssertionError("Client API authentication failures must have a distinct safe error type")


def test_unreadable_operator_key_is_a_configuration_error(monkeypatch):
    def unreadable_secret(_name):
        raise RuntimeError("decryption failed")

    monkeypatch.setattr(application_api, "get_operator_secret", unreadable_secret)

    try:
        asyncio.run(application_api.verify_application_user_identity("123", "waynepanel"))
    except application_api.ApplicationAPIConfigurationError:
        pass
    else:
        raise AssertionError("An unreadable operator key must be classified as a configuration error")




def test_server_list_owner_flag_in_attributes_grants_only_supported_power_permissions():
    server = pterodactyl._sanitise_server({
        "object": "server",
        "attributes": {
            "server_owner": True,
            "identifier": "1a7ce997",
            "name": "Twitch Bot",
        },
        # The list endpoint uses top-level meta for pagination, not server permissions.
        "meta": {"pagination": {"total": 1, "current_page": 1}},
    })

    assert server is not None
    assert server["is_server_owner"] is True
    assert server["permissions"] == [
        "control.restart", "control.start", "control.stop", "websocket.connect"
    ]


def test_customer_client_api_returns_sanitised_server_egg(monkeypatch):
    calls = []

    async def fake_request(origin, token, endpoint):
        calls.append((origin, token, endpoint))
        return {
            "attributes": {
                "relationships": {
                    "egg": {
                        "object": "egg",
                        "attributes": {
                            "uuid": "9b2c6d4e-1234-4abc-8def-1234567890ab",
                            "name": "Minecraft\x00 Paper",
                        },
                    }
                }
            }
        }

    monkeypatch.setattr(pterodactyl, "_request_json", fake_request)
    egg = asyncio.run(pterodactyl.get_server_egg(
        "https://panel.example.test", "ptlc_customer_key_value", "1a7ce997"
    ))

    assert calls == [(
        "https://panel.example.test",
        "ptlc_customer_key_value",
        "/api/client/servers/1a7ce997?include=egg",
    )]
    assert egg == {
        "uuid": "9b2c6d4e-1234-4abc-8def-1234567890ab",
        "name": "Minecraft Paper",
    }


def test_customer_client_api_egg_lookup_returns_unknown_for_missing_or_invalid_relationship(monkeypatch):
    async def missing_relationship(_origin, _token, _endpoint):
        return {"attributes": {"relationships": {}}}

    monkeypatch.setattr(pterodactyl, "_request_json", missing_relationship)
    assert asyncio.run(pterodactyl.get_server_egg(
        "https://panel.example.test", "ptlc_customer_key_value", "1a7ce997"
    )) is None

    async def malformed_relationship(_origin, _token, _endpoint):
        return {
            "attributes": {
                "relationships": {
                    "egg": {"attributes": {"uuid": "not-a-uuid", "name": "Unknown"}}
                }
            }
        }

    monkeypatch.setattr(pterodactyl, "_request_json", malformed_relationship)
    assert asyncio.run(pterodactyl.get_server_egg(
        "https://panel.example.test", "ptlc_customer_key_value", "1a7ce997"
    )) is None


def test_customer_client_api_egg_lookup_rejects_invalid_server_identifier(monkeypatch):
    async def unexpected_request(*_args):
        raise AssertionError("Invalid server identifiers must not reach the Panel")

    monkeypatch.setattr(pterodactyl, "_request_json", unexpected_request)
    try:
        asyncio.run(pterodactyl.get_server_egg(
            "https://panel.example.test", "ptlc_customer_key_value", "../other"
        ))
    except pterodactyl.PterodactylError:
        pass
    else:
        raise AssertionError("Invalid server identifiers must be rejected")


def test_list_installed_eggs_reads_only_panel_1x_nest_and_egg_metadata(monkeypatch):
    calls = []

    class FakeResponse:
        status_code = 200
        is_redirect = False

        def __init__(self, payload):
            self.payload = payload

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def aiter_bytes(self):
            yield json.dumps(self.payload).encode()

    class FakeClient:
        def __init__(self, **kwargs):
            assert kwargs["trust_env"] is False
            assert kwargs["follow_redirects"] is False

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        def stream(self, method, url, *, headers):
            calls.append((method, url, headers))
            if url.endswith("/api/application/nests?per_page=100"):
                return FakeResponse({
                    "data": [{"attributes": {"id": 3, "name": "Minecraft"}}],
                    "meta": {"pagination": {"total_pages": 1}},
                })
            if url.endswith("/api/application/nests/3/eggs?per_page=100"):
                return FakeResponse({
                    "data": [{
                        "attributes": {
                            "id": 17,
                            "name": "Paper",
                            "uuid": "egg-uuid",
                            "author": "admin@example.invalid",
                            "updated_at": "2026-12-01T00:00:00+00:00",
                            "startup": "DO NOT RETURN THIS",
                            "script": {"install": "DO NOT RETURN THIS"},
                        }
                    }],
                    "meta": {"pagination": {"total_pages": 1}},
                })
            raise AssertionError("Unexpected or non-read-only Panel endpoint: " + url)

    monkeypatch.setattr(application_api, "get_operator_secret", lambda _name: "ptla_read_only_key")
    monkeypatch.setattr(application_api, "configured_operator_panel_origin", lambda: "https://panel.example.test")
    monkeypatch.setattr(application_api.httpx, "AsyncClient", FakeClient)

    result = asyncio.run(application_api.list_installed_eggs())

    assert result["panel_version_family"] == "1.x"
    assert result["nest_count"] == 1
    assert result["egg_count"] == 1
    assert result["eggs"] == [{
        "id": 17,
        "name": "Paper",
        "nest_id": 3,
        "nest_name": "Minecraft",
        "uuid": "egg-uuid",
        "author": "admin@example.invalid",
        "updated_at": "2026-12-01T00:00:00+00:00",
    }]
    assert all(method == "GET" for method, _url, _headers in calls)
    assert all(headers["Authorization"] == "Bearer ptla_read_only_key" for _m, _u, headers in calls)


def test_list_installed_eggs_rejects_missing_egg_read_permission(monkeypatch):
    class FakeResponse:
        status_code = 403
        is_redirect = False

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

    class FakeClient:
        def __init__(self, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        def stream(self, *_args, **_kwargs):
            return FakeResponse()

    monkeypatch.setattr(application_api, "get_operator_secret", lambda _name: "ptla_read_only_key")
    monkeypatch.setattr(application_api, "configured_operator_panel_origin", lambda: "https://panel.example.test")
    monkeypatch.setattr(application_api.httpx, "AsyncClient", FakeClient)

    try:
        asyncio.run(application_api.list_installed_eggs())
    except application_api.ApplicationAPIConfigurationError as exc:
        assert "Egg/Nest read permission" in str(exc)
    else:
        raise AssertionError("Missing Egg/Nest read permission must be reported safely")


def test_application_list_parser_rejects_unbounded_or_malformed_pagination():
    from orinoco.hosting.application_api import _safe_panel_list_attributes
    from orinoco.hosting.pterodactyl import PterodactylError

    try:
        _safe_panel_list_attributes({"data": [], "meta": {"pagination": {"total_pages": 21}}}, label="Egg")
    except PterodactylError:
        pass
    else:
        raise AssertionError("Excessive pagination must be rejected")



def test_application_api_resolves_canonical_account_identity_without_username_input(monkeypatch):
    calls = []

    class FakeResponse:
        status_code = 200
        is_redirect = False

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def aiter_bytes(self):
            yield b'{"attributes":{"id":123,"username":"CanonicalPanelUser"}}'

    class FakeClient:
        def __init__(self, **kwargs):
            assert kwargs["trust_env"] is False
            assert kwargs["follow_redirects"] is False

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        def stream(self, method, url, *, headers):
            calls.append((method, url, headers))
            return FakeResponse()

    monkeypatch.setattr(application_api, "get_operator_secret", lambda _name: "ptla_operator_secret_value")
    monkeypatch.setattr(application_api, "configured_operator_panel_origin", lambda: "https://panel.example.test")
    monkeypatch.setattr(application_api.httpx, "AsyncClient", FakeClient)

    identity = asyncio.run(application_api.get_application_user_identity("123"))
    assert identity == {"id": "123", "username": "canonicalpaneluser"}
    assert calls[0][0] == "GET"
    assert calls[0][1] == "https://panel.example.test/api/application/users/123"
    assert calls[0][2]["Authorization"] == "Bearer ptla_operator_secret_value"


def test_application_api_canonical_identity_rejects_non_numeric_or_noncanonical_ids(monkeypatch):
    def unexpected_secret(_name):
        raise AssertionError("Malformed IDs must be rejected before reading credentials")

    monkeypatch.setattr(application_api, "get_operator_secret", unexpected_secret)
    assert asyncio.run(application_api.get_application_user_identity("customer-42")) is None
    assert asyncio.run(application_api.get_application_user_identity("0")) is None
    assert asyncio.run(application_api.get_application_user_identity("00123")) is None


def test_application_api_canonical_identity_returns_none_for_unknown_panel_account(monkeypatch):
    class FakeResponse:
        status_code = 404
        is_redirect = False

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

    class FakeClient:
        def __init__(self, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        def stream(self, *_args, **_kwargs):
            return FakeResponse()

    monkeypatch.setattr(application_api, "get_operator_secret", lambda _name: "ptla_operator_secret_value")
    monkeypatch.setattr(application_api, "configured_panel_origin", lambda: "https://panel.example.test")
    monkeypatch.setattr(application_api.httpx, "AsyncClient", FakeClient)

    assert asyncio.run(application_api.get_application_user_identity("987654")) is None


def test_application_api_canonical_identity_rejects_malformed_panel_identity(monkeypatch):
    class FakeResponse:
        status_code = 200
        is_redirect = False

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def aiter_bytes(self):
            yield b'{"attributes":{"id":999,"username":"not-the-requested-account"}}'

    class FakeClient:
        def __init__(self, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        def stream(self, *_args, **_kwargs):
            return FakeResponse()

    monkeypatch.setattr(application_api, "get_operator_secret", lambda _name: "ptla_operator_secret_value")
    monkeypatch.setattr(application_api, "configured_panel_origin", lambda: "https://panel.example.test")
    monkeypatch.setattr(application_api.httpx, "AsyncClient", FakeClient)

    from orinoco.hosting.pterodactyl import PterodactylError
    try:
        asyncio.run(application_api.get_application_user_identity("123"))
    except PterodactylError:
        pass
    else:
        raise AssertionError("A mismatched returned account ID must be rejected")


def test_application_api_lists_only_exact_servers_owned_by_verified_customer(monkeypatch):
    calls = []

    async def verified_identity(account_id):
        assert account_id == "123"
        return {"id": "123", "username": "customer"}

    class FakeResponse:
        status_code = 200
        is_redirect = False

        def __init__(self, payload):
            self.payload = payload

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def aiter_bytes(self):
            yield json.dumps(self.payload).encode()

    class FakeClient:
        def __init__(self, **kwargs):
            assert kwargs["trust_env"] is False
            assert kwargs["follow_redirects"] is False

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        def stream(self, method, url, *, headers):
            calls.append((method, url, headers))
            return FakeResponse({
                "data": [
                    {"attributes": {"owner_id": 123, "identifier": "serverA"}},
                    {"attributes": {"owner_id": 999, "identifier": "otherOwner"}},
                    {"attributes": {"owner_id": "123", "identifier": "serverB"}},
                ],
                "meta": {"pagination": {"total_pages": 1}},
            })

    monkeypatch.setattr(application_api, "get_application_user_identity", verified_identity)
    monkeypatch.setattr(application_api, "get_operator_secret", lambda _name: "ptla_operator_secret_value")
    monkeypatch.setattr(application_api, "configured_operator_panel_origin", lambda: "https://panel.example.test")
    monkeypatch.setattr(application_api.httpx, "AsyncClient", FakeClient)

    identifiers = asyncio.run(application_api.list_application_user_server_identifiers("123"))
    assert identifiers == ["serverA", "serverB"]
    assert calls[0][0] == "GET"
    assert calls[0][1] == (
        "https://panel.example.test/api/application/servers?filter[owner_id]=123&per_page=100&page=1"
    )


def test_application_api_customer_server_inventory_rejects_invalid_identifier(monkeypatch):
    async def unexpected_identity(_account_id):
        raise AssertionError("Malformed tenant IDs must be rejected before lookup")

    monkeypatch.setattr(application_api, "get_application_user_identity", unexpected_identity)
    assert asyncio.run(application_api.list_application_user_server_identifiers("customer-123")) == []
