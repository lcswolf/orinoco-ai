"""Tests for the short-lived public WHMCS catalogue cache."""

import sqlite3

from orinoco.business.cache import (
    get_business_catalogue,
    get_business_catalogue_status,
    store_business_catalogue,
)


def _products():
    return [{
        "product_id": 12,
        "name": "Minecraft Hosting",
        "description": "Managed Minecraft server hosting.",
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


def test_business_catalogue_cache_stores_only_operator_public_products(tmp_path):
    database = tmp_path / "business-catalogue.sqlite3"
    stored = store_business_catalogue(
        "https://billing.example.org/whmcs",
        _products(),
        database_path=database,
    )
    cached = get_business_catalogue(
        "https://billing.example.org/whmcs",
        max_age_seconds=300,
        database_path=database,
    )
    status = get_business_catalogue_status(
        "https://billing.example.org/whmcs",
        database_path=database,
    )
    assert stored["product_count"] == 1
    assert cached is not None
    assert cached["products"] == _products()
    assert status["product_count"] == 1
    assert "secret" not in str(status)


def test_business_catalogue_cache_is_scoped_to_configured_whmcs_origin(tmp_path):
    database = tmp_path / "business-catalogue-isolation.sqlite3"
    store_business_catalogue(
        "https://old.example.org",
        _products(),
        database_path=database,
    )
    assert get_business_catalogue(
        "https://new.example.org",
        max_age_seconds=300,
        database_path=database,
    ) is None


def test_expired_business_catalogue_is_never_returned_as_current(tmp_path):
    database = tmp_path / "business-catalogue-expired.sqlite3"
    store_business_catalogue(
        "https://billing.example.org",
        _products(),
        database_path=database,
    )
    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE business_catalogue_cache SET fetched_at = ?",
            ("2020-01-01T00:00:00+00:00",),
        )
    assert get_business_catalogue(
        "https://billing.example.org",
        max_age_seconds=300,
        database_path=database,
    ) is None


def test_business_catalogue_cache_rejects_unsafe_urls_and_oversized_products(tmp_path):
    import pytest

    with pytest.raises(ValueError, match="HTTPS"):
        store_business_catalogue("http://billing.example.org", [], database_path=tmp_path / "x.sqlite3")
    with pytest.raises(ValueError, match="product limit"):
        store_business_catalogue("https://billing.example.org", [{}] * 101, database_path=tmp_path / "x.sqlite3")
