"""Tests for persistent operator-shared business website knowledge."""

import pytest

from orinoco.business.cache import (
    get_business_website_status,
    record_business_website_failure,
    search_business_website_pages,
    store_business_website_pages,
)
from orinoco.research.webpage import FetchedPage


def test_business_website_pages_are_stored_and_searchable(tmp_path):
    database = tmp_path / "business-pages.sqlite3"
    pages = [
        FetchedPage(
            url="https://business.example.org/",
            title="Home",
            text="Welcome to the business website.",
        ),
        FetchedPage(
            url="https://business.example.org/services/minecraft",
            title="Minecraft Game Server Hosting",
            text="Our Minecraft hosting plans include fast storage, backups and support.",
        ),
    ]
    result = store_business_website_pages(
        "https://business.example.org",
        pages,
        complete=True,
        database_path=database,
    )
    assert result["stored_pages"] == 2
    matches = search_business_website_pages(
        "Minecraft hosting plans",
        website_url="https://business.example.org",
        database_path=database,
    )
    assert matches[0]["title"] == "Minecraft Game Server Hosting"
    assert matches[0]["url"].endswith("/services/minecraft")
    assert "fast storage" in matches[0]["content"]
    status = get_business_website_status(
        "https://business.example.org",
        database_path=database,
    )
    assert status["indexed_pages"] == 2
    assert status["complete"] is True


def test_partial_website_sync_does_not_delete_previously_indexed_pages(tmp_path):
    database = tmp_path / "business-partial.sqlite3"
    store_business_website_pages(
        "https://business.example.org",
        [
            FetchedPage(
                url="https://business.example.org/services/vps",
                title="VPS hosting",
                text="Virtual private server hosting packages and specifications.",
            ),
            FetchedPage(
                url="https://business.example.org/services/game",
                title="Game hosting",
                text="Game server hosting packages and supported games.",
            ),
        ],
        complete=True,
        database_path=database,
    )
    initial_status = get_business_website_status(
        "https://business.example.org",
        database_path=database,
    )
    initial_success_at = initial_status["last_success_at"]
    store_business_website_pages(
        "https://business.example.org",
        [
            FetchedPage(
                url="https://business.example.org/services/vps",
                title="Updated VPS hosting",
                text="Updated virtual private server hosting packages.",
            )
        ],
        complete=False,
        failed_pages=1,
        database_path=database,
    )
    matches = search_business_website_pages(
        "game server hosting",
        website_url="https://business.example.org",
        database_path=database,
    )
    assert matches
    assert matches[0]["title"] == "Game hosting"
    status = get_business_website_status(
        "https://business.example.org",
        database_path=database,
    )
    assert status["indexed_pages"] == 2
    assert status["complete"] is False
    assert status["last_success_at"] == initial_success_at


def test_business_website_cache_rejects_cross_origin_page(tmp_path):
    with pytest.raises(ValueError, match="outside"):
        store_business_website_pages(
            "https://business.example.org",
            [
                FetchedPage(
                    url="https://other.example/private",
                    title="Not allowed",
                    text="This page must not enter operator business knowledge.",
                )
            ],
            complete=True,
            database_path=tmp_path / "business-origin.sqlite3",
        )


def test_business_website_failure_status_does_not_store_remote_error_text(tmp_path):
    database = tmp_path / "business-failure.sqlite3"
    record_business_website_failure(
        "https://business.example.org",
        "Website sync failed: api-secret=do-not-store",
        database_path=database,
    )
    status = get_business_website_status(
        "https://business.example.org",
        database_path=database,
    )
    assert status["last_error_code"] == "website_sync_failed"
    assert "do-not-store" not in str(status)



def test_business_page_search_never_mixes_different_configured_sites(tmp_path):
    database = tmp_path / "business-site-isolation.sqlite3"
    store_business_website_pages(
        "https://old.example.org",
        [FetchedPage(
            url="https://old.example.org/services",
            title="Old hosting packages",
            text="Old provider offers legacy game hosting packages.",
        )],
        complete=True,
        database_path=database,
    )
    store_business_website_pages(
        "https://new.example.org",
        [FetchedPage(
            url="https://new.example.org/services",
            title="Current hosting packages",
            text="Current provider offers modern game hosting packages.",
        )],
        complete=True,
        database_path=database,
    )
    matches = search_business_website_pages(
        "game hosting packages",
        website_url="https://new.example.org",
        database_path=database,
    )
    assert len(matches) == 1
    assert matches[0]["title"] == "Current hosting packages"
    assert search_business_website_pages(
        "game hosting packages",
        website_url="https://old.example.org",
        database_path=database,
    ) == []



def test_business_website_search_supports_welsh_diacritics(tmp_path):
    database = tmp_path / "business-welsh.sqlite3"
    store_business_website_pages(
        "https://business.example.org",
        [FetchedPage(
            url="https://business.example.org/cy/gwasanaethau",
            title="Gwasanaethau Gwe",
            text="Rydym yn cynnig gwasanaethau gwe a gweinyddion gemau.",
        )],
        complete=True,
        database_path=database,
    )
    matches = search_business_website_pages(
        "gwasanaethau gwe",
        website_url="https://business.example.org",
        database_path=database,
    )
    assert matches
    assert matches[0]["title"] == "Gwasanaethau Gwe"



def test_first_partial_business_website_crawl_has_no_success_timestamp(tmp_path):
    database = tmp_path / "business-first-partial.sqlite3"
    store_business_website_pages(
        "https://business.example.org",
        [FetchedPage(
            url="https://business.example.org/",
            title="Home",
            text="Public business website content indexed from the home page.",
        )],
        complete=False,
        failed_pages=1,
        truncated=True,
        database_path=database,
    )
    status = get_business_website_status(
        "https://business.example.org",
        database_path=database,
    )
    assert status["last_success_at"] is None
    assert status["complete"] is False



def test_failed_sync_preserves_last_good_pages_but_marks_latest_attempt_failed(tmp_path):
    database = tmp_path / "business-failed-after-success.sqlite3"
    store_business_website_pages(
        "https://business.example.org",
        [FetchedPage(
            url="https://business.example.org/services",
            title="Hosting services",
            text="Public hosting services and available packages.",
        )],
        complete=True,
        database_path=database,
    )
    before = get_business_website_status(
        "https://business.example.org",
        database_path=database,
    )
    record_business_website_failure(
        "https://business.example.org",
        "website_sync_failed",
        database_path=database,
    )
    after = get_business_website_status(
        "https://business.example.org",
        database_path=database,
    )
    assert after["indexed_pages"] == 1
    assert after["last_success_at"] == before["last_success_at"]
    assert after["complete"] is False
    assert after["last_error_code"] == "website_sync_failed"



def test_business_page_search_is_scoped_to_configured_site_root_path(tmp_path):
    database = tmp_path / "business-root-path-isolation.sqlite3"
    store_business_website_pages(
        "https://business.example.org/old",
        [FetchedPage(
            url="https://business.example.org/old/services",
            title="Old hosting information",
            text="Old hosting plans and retired packages.",
        )],
        complete=True,
        database_path=database,
    )
    store_business_website_pages(
        "https://business.example.org/new",
        [FetchedPage(
            url="https://business.example.org/new/services",
            title="New hosting information",
            text="New hosting plans and current packages.",
        )],
        complete=False,
        failed_pages=1,
        database_path=database,
    )
    matches = search_business_website_pages(
        "hosting plans",
        website_url="https://business.example.org/new",
        database_path=database,
    )
    assert len(matches) == 1
    assert matches[0]["title"] == "New hosting information"
