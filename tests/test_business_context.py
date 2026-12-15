"""Tests for shared business website and WHMCS context retrieval."""

import asyncio

from orinoco.business import context as business_context
from orinoco.runtime_settings import reset_runtime_settings


def _enable_business(monkeypatch, tmp_path):
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(tmp_path / "business-context.sqlite3"))
    monkeypatch.setenv("ENABLE_BUSINESS_KNOWLEDGE", "true")
    monkeypatch.setenv("ENABLE_SALES_ASSISTANT", "true")
    monkeypatch.setenv("ORINOCO_BUSINESS_WEBSITE_URL", "https://business.example.org")
    monkeypatch.setenv("ORINOCO_WHMCS_URL", "https://billing.example.org")
    monkeypatch.setenv("ORINOCO_BUSINESS_CATALOGUE_CACHE_TTL_MINUTES", "5")
    reset_runtime_settings()


def test_business_intent_detection_supports_english_and_welsh():
    assert business_context.is_business_question("What services does Cymru Hosting offer?")
    assert business_context.is_business_question("How much is Minecraft hosting?")
    assert business_context.is_business_question("Hello, I need some website hosting")
    assert business_context.is_business_question("I'm looking for shared hosting")
    assert business_context.is_business_question("Pa wasanaethau a gynigir?")
    assert not business_context.is_business_question("My Minecraft server crashed again.")


def test_relevant_products_excludes_hidden_and_retired_products():
    products = [
        {"name": "Minecraft Hosting", "description": "Game hosting", "hidden": False, "retired": False},
        {"name": "Hidden plan", "description": "Minecraft", "hidden": True, "retired": False},
        {"name": "Old plan", "description": "Minecraft", "hidden": False, "retired": True},
    ]
    selected = business_context._relevant_products(products, "Minecraft hosting")
    assert [item["name"] for item in selected] == ["Minecraft Hosting"]
    assert business_context._relevant_products(
        products,
        "Dedicated web hosting",
    ) == []
    assert business_context._relevant_products(
        [
            {"name": "Unknown status", "description": "Minecraft", "hidden": None, "retired": False},
            {"name": "Unknown retirement", "description": "Minecraft", "hidden": False, "retired": None},
        ],
        "Minecraft hosting",
    ) == []


def test_business_context_combines_indexed_website_and_fresh_whmcs_products(monkeypatch, tmp_path):
    _enable_business(monkeypatch, tmp_path)
    fetched = []

    def website_search(*_args, **_kwargs):
        return [{
            "title": "Minecraft Hosting",
            "url": "https://business.example.org/minecraft-hosting",
            "content": "Managed Minecraft hosting with DDoS protection and support.",
            "fetched_at": "2026-12-04T10:00:00+00:00",
        }]

    def no_cache(*_args, **_kwargs):
        return None

    def secret(name, **_kwargs):
        return {"whmcs_api_identifier": "api-id", "whmcs_api_secret": "api-secret"}[name]

    async def fetch(identifier, secret_value, *, base_url):
        fetched.append((identifier, secret_value, base_url))
        return [{
            "product_id": 12,
            "name": "Minecraft Hosting",
            "description": "Managed game server hosting.",
            "hidden": False,
            "retired": False,
            "pricing": [{
                "currency": "GBP",
                "billing_period": "monthly",
                "amount": "8.50",
                "setup_fee": "2.00",
            }],
            "order_url": "https://billing.example.org/cart.php?a=add&pid=12",
        }]

    def store(base_url, products, **_kwargs):
        assert base_url == "https://billing.example.org"
        assert len(products) == 1
        return {"fetched_at": "2026-12-04T10:05:00+00:00", "product_count": 1}

    monkeypatch.setattr(business_context, "search_business_website_pages", website_search)
    monkeypatch.setattr(business_context, "get_business_catalogue", no_cache)
    monkeypatch.setattr(business_context, "get_operator_secret", secret)
    monkeypatch.setattr(business_context, "fetch_whmcs_catalogue", fetch)
    monkeypatch.setattr(business_context, "store_business_catalogue", store)

    result = asyncio.run(business_context.build_business_context(
        "What is the price for Minecraft hosting?",
        database_path=tmp_path / "business-context.sqlite3",
    ))

    assert result is not None
    assert "Managed Minecraft hosting with DDoS protection" in result.section
    assert "GBP 8.50 per month; setup fee GBP 2.00" in result.section
    assert "https://billing.example.org/cart.php?a=add&pid=12" in result.section
    assert fetched == [("api-id", "api-secret", "https://billing.example.org")]
    assert [source["source_type"] for source in result.sources] == ["website", "whmcs"]


def test_business_context_never_uses_expired_catalogue_when_live_refresh_fails(monkeypatch, tmp_path):
    _enable_business(monkeypatch, tmp_path)

    monkeypatch.setattr(business_context, "search_business_website_pages", lambda *_args, **_kwargs: [])
    monkeypatch.setattr(business_context, "get_business_catalogue", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(business_context, "get_operator_secret", lambda *_args, **_kwargs: "configured")

    async def failed_fetch(*_args, **_kwargs):
        raise business_context.WhmcsError("secret response body must not appear")

    monkeypatch.setattr(business_context, "fetch_whmcs_catalogue", failed_fetch)
    result = asyncio.run(business_context.build_business_context(
        "How much is Minecraft hosting?",
        database_path=tmp_path / "business-context.sqlite3",
    ))

    assert result is not None
    assert "current whmcs catalogue unavailable" in result.section.casefold()
    assert "secret response body" not in result.section
    assert "do not quote a price" in result.section.casefold()


def test_business_context_does_not_query_whmcs_when_sales_assistant_disabled(monkeypatch, tmp_path):
    _enable_business(monkeypatch, tmp_path)
    monkeypatch.setattr(
        business_context,
        "get_runtime_setting",
        lambda key: {
            "modules.business_knowledge": True,
            "modules.sales_assistant": False,
            "business.website_url": "https://business.example.org",
        }.get(key),
    )
    monkeypatch.setattr(business_context, "search_business_website_pages", lambda *_args, **_kwargs: [])
    monkeypatch.setattr(
        business_context,
        "fetch_whmcs_catalogue",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("WHMCS must stay disabled")),
    )
    result = asyncio.run(business_context.build_business_context(
        "What services does Cymru Hosting offer?",
        database_path=tmp_path / "business-context.sqlite3",
    ))
    assert result is not None
    assert "No matching operator website pages" in result.section



def test_business_context_warns_when_operator_website_is_not_configured(monkeypatch, tmp_path):
    _enable_business(monkeypatch, tmp_path)
    monkeypatch.delenv("ORINOCO_BUSINESS_WEBSITE_URL", raising=False)
    monkeypatch.setenv("ENABLE_SALES_ASSISTANT", "false")
    reset_runtime_settings()
    result = asyncio.run(business_context.build_business_context(
        "What services does Cymru Hosting offer?",
        database_path=tmp_path / "business-context.sqlite3",
    ))
    assert result is not None
    assert "website is not configured" in result.section
    assert "Do not invent company-specific services" in result.section



def test_failed_whmcs_refresh_uses_short_backoff_to_avoid_repeated_api_calls(monkeypatch, tmp_path):
    _enable_business(monkeypatch, tmp_path)
    monkeypatch.setattr(business_context, "search_business_website_pages", lambda *_args, **_kwargs: [])
    monkeypatch.setattr(business_context, "get_business_catalogue", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(business_context, "get_operator_secret", lambda *_args, **_kwargs: "configured")
    business_context._CATALOGUE_FAILURE_UNTIL.clear()
    calls = 0

    async def failed_fetch(*_args, **_kwargs):
        nonlocal calls
        calls += 1
        raise business_context.WhmcsError("catalogue unavailable")

    monkeypatch.setattr(business_context, "fetch_whmcs_catalogue", failed_fetch)

    async def exercise():
        first = await business_context.build_business_context(
            "How much is Minecraft hosting?",
            database_path=tmp_path / "business-context.sqlite3",
        )
        second = await business_context.build_business_context(
            "How much is Minecraft hosting?",
            database_path=tmp_path / "business-context.sqlite3",
        )
        return first, second

    first, second = asyncio.run(exercise())
    assert first is not None and second is not None
    assert calls == 1



def test_business_context_provides_safe_fallback_when_modules_are_disabled(monkeypatch, tmp_path):
    monkeypatch.setattr(
        business_context,
        "get_runtime_setting",
        lambda key: {
            "modules.business_knowledge": False,
            "modules.sales_assistant": False,
            "business.website_url": "",
            "business.whmcs_url": "",
        }[key],
    )
    result = asyncio.run(business_context.build_business_context(
        "Hello, I need some website hosting",
        database_path=tmp_path / "business-context.sqlite3",
    ))
    assert result is not None
    assert "modules are disabled" in result.section
    assert "Do not claim or imply" in result.section
    assert "do not promote unrelated service categories" in result.section



def test_broad_catalogue_question_includes_a_wider_product_shortlist():
    products = [
        {
            "name": f"Hosting Package {index}",
            "description": "Managed hosting package",
            "hidden": False,
            "retired": False,
        }
        for index in range(30)
    ]
    selected = business_context._relevant_products(products, "What packages do you offer?")
    assert len(selected) == 24
    assert selected[0]["name"] == "Hosting Package 0"
    assert selected[-1]["name"] == "Hosting Package 23"
