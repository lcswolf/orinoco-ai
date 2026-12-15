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
        "control.restart", "control.start", "control.stop"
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
                            "id": 17,
                            "name": "Minecraft\\x00 Paper",
                            "author": "maintainer@example.test",
                            "script": {"install": "must never be returned"},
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
        "id": "17",
        "name": "Minecraft Paper",
        "author": "maintainer@example.test",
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
                    "egg": {"attributes": {"id": 0, "name": "Unknown"}}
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
