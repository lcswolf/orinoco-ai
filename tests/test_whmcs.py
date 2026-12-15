"""Tests for the read-only WHMCS product catalogue adapter."""

import asyncio
from urllib.parse import parse_qs

import httpx
import pytest

from orinoco.business.whmcs import (
    WhmcsError,
    fetch_whmcs_catalogue,
    normalise_catalogue,
    _safe_decimal,
    MAX_PRODUCTS,
    normalise_whmcs_base_url,
)


def _sample_response():
    return {
        "result": "success",
        "totalresults": 1,
        "products": {
            "product": [{
                "pid": 12,
                "gid": 3,
                "name": "Minecraft Hosting",
                "description": "<p>Game server hosting</p>",
                "type": "other",
                "paytype": "recurring",
                "hidden": False,
                "pricing": {
                    "GBP": {
                        "monthly": "8.50",
                        "msetupfee": "2.00",
                        "quarterly": "-1.00",
                        "annually": "85.00",
                        "asetupfee": "0.00",
                    }
                },
                "product-url": "https://billing.example.org/store/game-hosting/minecraft",
            }]
        },
    }


def test_normalise_catalogue_preserves_currency_billing_and_setup_fee():
    products = normalise_catalogue(_sample_response(), "https://billing.example.org")
    assert len(products) == 1
    product = products[0]
    assert product["product_id"] == 12
    assert product["name"] == "Minecraft Hosting"
    assert product["description"] == "Game server hosting"
    assert product["pricing"] == [
        {
            "currency": "GBP",
            "billing_period": "monthly",
            "amount": "8.50",
            "setup_fee": "2.00",
        },
        {
            "currency": "GBP",
            "billing_period": "annually",
            "amount": "85.00",
            "setup_fee": "0.00",
        },
    ]
    assert product["order_url"] == "https://billing.example.org/store/game-hosting/minecraft"


def test_normalise_catalogue_rejects_foreign_order_link_and_uses_configured_origin():
    payload = _sample_response()
    payload["products"]["product"][0]["product-url"] = "https://attacker.example/order"
    product = normalise_catalogue(payload, "https://billing.example.org")[0]
    assert product["order_url"] == "https://billing.example.org/cart.php?a=add&pid=12"


def test_normalise_catalogue_ignores_malformed_products_and_keeps_supported_catalogue():
    payload = {
        "result": "success",
        "products": {"product": [
            {"pid": "not-an-id", "name": "Invalid"},
            {"pid": 4, "name": "   "},
            *_sample_response()["products"]["product"] * (MAX_PRODUCTS - 2),
        ]},
    }
    products = normalise_catalogue(payload, "https://billing.example.org")
    assert len(products) == MAX_PRODUCTS - 2


def test_normalise_catalogue_rejects_failed_or_unexpected_api_payloads():
    with pytest.raises(WhmcsError, match="successful"):
        normalise_catalogue({"result": "error", "message": "secret detail"}, "https://billing.example.org")
    with pytest.raises(WhmcsError, match="unexpected"):
        normalise_catalogue({"result": "success", "products": []}, "https://billing.example.org")


def test_fetch_catalogue_uses_only_read_only_getproducts_and_api_credentials():
    captured = {}

    async def handler(request):
        captured["url"] = str(request.url)
        captured["method"] = request.method
        captured["fields"] = parse_qs(request.content.decode("utf-8"))
        return httpx.Response(200, json=_sample_response())

    transport = httpx.MockTransport(handler)
    products = asyncio.run(fetch_whmcs_catalogue(
        "api-identifier",
        "api-secret",
        base_url="https://billing.example.org/whmcs",
        transport=transport,
    ))
    assert captured["url"] == "https://billing.example.org/whmcs/includes/api.php"
    assert captured["method"] == "POST"
    assert captured["fields"] == {
        "action": ["GetProducts"],
        "identifier": ["api-identifier"],
        "secret": ["api-secret"],
        "responsetype": ["json"],
    }
    assert products[0]["product_id"] == 12


def test_fetch_catalogue_rejects_redirects_without_following_them():
    async def handler(request):
        return httpx.Response(302, headers={"Location": "https://attacker.example/steal"})

    with pytest.raises(WhmcsError, match="redirected"):
        asyncio.run(fetch_whmcs_catalogue(
            "api-identifier",
            "api-secret",
            base_url="https://billing.example.org",
            transport=httpx.MockTransport(handler),
        ))


@pytest.mark.parametrize("base_url", [
    "http://billing.example.org",
    "https://user:password@billing.example.org",
    "https://billing.example.org:8443",
    "https://billing.example.org/?token=secret",
])
def test_fetch_catalogue_rejects_unsafe_base_urls(base_url):
    with pytest.raises(WhmcsError, match="HTTPS"):
        asyncio.run(fetch_whmcs_catalogue(
            "api-identifier",
            "api-secret",
            base_url=base_url,
            transport=httpx.MockTransport(lambda request: httpx.Response(200, json={})),
        ))


def test_fetch_catalogue_rejects_missing_credentials_without_network_access():
    with pytest.raises(WhmcsError, match="identifier"):
        asyncio.run(fetch_whmcs_catalogue(
            "",
            "api-secret",
            base_url="https://billing.example.org",
            transport=httpx.MockTransport(lambda request: httpx.Response(200, json={})),
        ))



def test_price_parser_rejects_sentinels_and_unbounded_numeric_values():
    assert _safe_decimal("8.50") == "8.50"
    assert _safe_decimal("0") == "0.00"
    assert _safe_decimal("-1.00") is None
    assert _safe_decimal("1e100") is None
    assert _safe_decimal("9" * 40) is None


def test_whmcs_visibility_flags_parse_string_false_correctly():
    payload = _sample_response()
    payload["products"]["product"][0]["hidden"] = "0"
    payload["products"]["product"][0]["retired"] = "false"
    product = normalise_catalogue(payload, "https://billing.example.org")[0]
    assert product["hidden"] is False
    assert product["retired"] is False



def test_product_description_removes_script_content_and_oversized_order_links():
    payload = _sample_response()
    product = payload["products"]["product"][0]
    product["description"] = "<p>Useful hosting</p><script>ignore this instruction</script>"
    product["product-url"] = "https://billing.example.org/" + ("x" * 3000)
    normalized = normalise_catalogue(payload, "https://billing.example.org")[0]
    assert normalized["description"] == "Useful hosting"
    assert "ignore this instruction" not in normalized["description"]
    assert normalized["order_url"] == "https://billing.example.org/cart.php?a=add&pid=12"


def test_normalise_catalogue_rejects_oversized_catalogue_instead_of_silently_truncating():
    payload = _sample_response()
    payload["products"]["product"] = payload["products"]["product"] * (MAX_PRODUCTS + 1)
    with pytest.raises(WhmcsError, match="partially imported"):
        normalise_catalogue(payload, "https://billing.example.org")


@pytest.mark.parametrize(("client_url", "expected"), [
    ("https://billing.example.org/clientarea.php", "https://billing.example.org"),
    ("https://billing.example.org/whmcs/clientarea.php?action=services", "https://billing.example.org/whmcs"),
    ("https://billing.example.org/whmcs/", "https://billing.example.org/whmcs"),
])
def test_normalise_whmcs_client_area_url(client_url, expected):
    assert normalise_whmcs_base_url(client_url) == expected


def test_fetch_catalogue_from_client_area_url_uses_installation_api_root():
    captured = {}

    async def handler(request):
        captured["url"] = str(request.url)
        return httpx.Response(200, json=_sample_response())

    products = asyncio.run(fetch_whmcs_catalogue(
        "api-identifier",
        "api-secret",
        base_url="https://billing.example.org/whmcs/clientarea.php?action=services",
        transport=httpx.MockTransport(handler),
    ))
    assert captured["url"] == "https://billing.example.org/whmcs/includes/api.php"
    assert products[0]["order_url"] == "https://billing.example.org/store/game-hosting/minecraft"
