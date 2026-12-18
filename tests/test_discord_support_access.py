"""Failure-injection tests for the production Ask Orinoco access preflight."""

import asyncio

import pytest

from orinoco.discord.support_access import (
    SupportAccess,
    SupportAccessDenied,
    revalidate_support_access,
    same_support_access,
)


async def _run_sync(function, *args, **kwargs):
    return function(*args, **kwargs)


def _account():
    return {
        "panel_origin": "https://panel.example.test",
        "encrypted_token": "encrypted-value",
    }


_UNSET = object()


def _dependencies(*, linked_user=42, account=_UNSET, origin=None, token=None, inventory=_UNSET):
    calls = []
    async def list_servers(actual_origin, actual_token):
        calls.append(("inventory", actual_origin, actual_token))
        if isinstance(inventory, Exception):
            raise inventory
        return [{"identifier": "server-abc"}] if inventory is _UNSET else inventory

    return {
        "calls": calls,
        "run_sync": _run_sync,
        "get_linked_user": lambda *args, **kwargs: linked_user,
        "get_account": lambda *args, **kwargs: _account() if account is _UNSET else account,
        "get_panel_origin": lambda: origin if origin is not None else "https://panel.example.test",
        "decrypt_token": lambda value: token if token is not None else "decrypted-token",
        "list_servers": list_servers,
    }


def _invoke(deps):
    return asyncio.run(revalidate_support_access(
        discord_user_id="123456",
        expected_linked_user_id=42,
        server_identifier="server-abc",
        database_path=":memory:",
        run_sync=deps["run_sync"],
        get_linked_user=deps["get_linked_user"],
        get_account=deps["get_account"],
        get_panel_origin=deps["get_panel_origin"],
        decrypt_token=deps["decrypt_token"],
        list_servers=deps["list_servers"],
    ))


def test_preflight_returns_fresh_account_and_token_for_exact_server():
    deps = _dependencies()
    result = _invoke(deps)
    assert result.linked_user_id == 42
    assert result.account == _account()
    assert result.panel_origin == "https://panel.example.test"
    assert result.client_token == "decrypted-token"
    assert deps["calls"] == [("inventory", "https://panel.example.test", "decrypted-token")]


@pytest.mark.parametrize("linked_user,account", [(None, _account()), (7, _account()), (42, None)])
def test_preflight_denies_missing_or_changed_customer_link(linked_user, account):
    deps = _dependencies(linked_user=linked_user, account=account)
    with pytest.raises(SupportAccessDenied, match="linked_account_changed"):
        _invoke(deps)
    assert deps["calls"] == []


def test_preflight_denies_panel_origin_mismatch_before_decrypt_or_inventory():
    deps = _dependencies(origin="https://unexpected.example.test")
    with pytest.raises(SupportAccessDenied, match="panel_origin_changed"):
        _invoke(deps)
    assert deps["calls"] == []


def test_preflight_fails_closed_when_credential_decryption_fails():
    deps = _dependencies()
    deps["decrypt_token"] = lambda value: (_ for _ in ()).throw(ValueError("secret detail"))
    with pytest.raises(SupportAccessDenied, match="panel_credentials_unavailable"):
        _invoke(deps)
    assert deps["calls"] == []


def test_preflight_fails_closed_when_inventory_lookup_fails():
    deps = _dependencies(inventory=TimeoutError("provider detail"))
    with pytest.raises(SupportAccessDenied, match="server_inventory_unavailable"):
        _invoke(deps)


@pytest.mark.parametrize("inventory", [None, {}, [], [{"identifier": "other-server"}], [{"identifier": 123}]])
def test_preflight_denies_missing_or_malformed_exact_server_inventory(inventory):
    deps = _dependencies(inventory=inventory)
    with pytest.raises(SupportAccessDenied, match="server_access_revoked"):
        _invoke(deps)


def test_same_support_access_accepts_unchanged_customer_account_and_credential():
    original = SupportAccess(
        linked_user_id=42, account={
            "panel_account_id": "7",
            "panel_origin": "https://panel.example.test",
            "encrypted_token": "ciphertext",
        },
        panel_origin="https://panel.example.test",
        client_token="ptlc_same",
    )
    refreshed = SupportAccess(
        linked_user_id=42, account={
            "panel_account_id": "7",
            "panel_origin": "https://panel.example.test",
            "encrypted_token": "ciphertext",
        },
        panel_origin="https://panel.example.test",
        client_token="ptlc_same",
    )
    assert same_support_access(original, refreshed)


def test_same_support_access_rejects_customer_account_origin_or_credential_changes():
    original = SupportAccess(
        linked_user_id=42, account={
            "panel_account_id": "7",
            "panel_origin": "https://panel.example.test",
            "encrypted_token": "ciphertext",
        },
        panel_origin="https://panel.example.test",
        client_token="ptlc_same",
    )
    changed_records = [
        SupportAccess(43, original.account, original.panel_origin, original.client_token),
        SupportAccess(42, {**original.account, "panel_account_id": "8"}, original.panel_origin, original.client_token),
        SupportAccess(42, {**original.account, "panel_origin": "https://other.example.test"}, original.panel_origin, original.client_token),
        SupportAccess(42, {**original.account, "encrypted_token": "rotated"}, original.panel_origin, "ptlc_rotated"),
        SupportAccess(42, original.account, "https://other.example.test", original.client_token),
    ]
    assert all(not same_support_access(original, changed) for changed in changed_records)


def test_same_support_access_fails_closed_for_incomplete_account_records():
    original = SupportAccess(42, {"panel_account_id": "7"}, "https://panel.example.test", "ptlc_same")
    incomplete = SupportAccess(42, {"panel_account_id": "7"}, "https://panel.example.test", "ptlc_same")
    assert not same_support_access(original, incomplete)
