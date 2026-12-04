"""Admin-only controls for operator business website indexing."""

from fastapi.testclient import TestClient

from orinoco.business.website import BusinessWebsiteCrawl
from orinoco.db import create_user, initialise_database
from orinoco.main import app
from orinoco.research.webpage import FetchedPage
from orinoco.runtime_settings import reset_runtime_settings


def _csrf(client: TestClient) -> str:
    return client.get("/api/auth/csrf").json()["csrf_token"]


def _sign_in(client: TestClient, username: str, password: str) -> None:
    response = client.post(
        "/api/auth/login",
        headers={"X-CSRF-Token": _csrf(client)},
        json={"username": username, "password": password},
    )
    assert response.status_code == 200


def test_admin_can_manually_index_business_website(tmp_path, monkeypatch):
    database = tmp_path / "business-admin.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    monkeypatch.setenv("ORINOCO_BUSINESS_WEBSITE_URL", "https://business.example.org")
    monkeypatch.setenv("ORINOCO_BUSINESS_WEBSITE_MAX_PAGES", "5")
    initialise_database(database)
    create_user(
        "businessadmin",
        "a-long-admin-password-123",
        role="admin",
        database_path=database,
    )
    reset_runtime_settings()

    async def fake_crawl(root_url, *, max_pages=20):
        assert root_url == "https://business.example.org"
        assert max_pages == 5
        return BusinessWebsiteCrawl(
            root_url=root_url,
            pages=[
                FetchedPage(
                    url=root_url,
                    title="Business home",
                    text="Public business information and service descriptions.",
                )
            ],
            failed_pages=0,
            truncated=False,
            complete=True,
        )

    monkeypatch.setattr(
        "orinoco.business.website.crawl_business_website",
        fake_crawl,
    )
    try:
        with TestClient(app, base_url="https://testserver") as client:
            _sign_in(client, "businessadmin", "a-long-admin-password-123")
            response = client.post(
                "/api/admin/business/website/sync",
                headers={"X-CSRF-Token": _csrf(client)},
            )
            status = client.get("/api/admin/business/website/status")
        assert response.status_code == 200
        assert response.json()["pages_indexed"] == 1
        assert response.json()["complete"] is True
        assert status.status_code == 200
        assert status.json()["indexed_pages"] == 1
    finally:
        reset_runtime_settings()


def test_business_website_sync_requires_admin_and_csrf(tmp_path, monkeypatch):
    database = tmp_path / "business-admin-guard.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    monkeypatch.setenv("ORINOCO_BUSINESS_WEBSITE_URL", "https://business.example.org")
    initialise_database(database)
    create_user(
        "businessuser",
        "a-long-user-password-123",
        database_path=database,
    )
    create_user(
        "businessadmin",
        "a-long-admin-password-456",
        role="admin",
        database_path=database,
    )
    reset_runtime_settings()
    try:
        with TestClient(app, base_url="https://testserver") as client:
            anonymous = client.post("/api/admin/business/website/sync")
            _sign_in(client, "businessuser", "a-long-user-password-123")
            ordinary = client.post(
                "/api/admin/business/website/sync",
                headers={"X-CSRF-Token": _csrf(client)},
            )
            client.post("/api/auth/logout", headers={"X-CSRF-Token": _csrf(client)})
            _sign_in(client, "businessadmin", "a-long-admin-password-456")
            no_csrf = client.post("/api/admin/business/website/sync")
        assert anonymous.status_code in {401, 403}
        assert ordinary.status_code == 403
        assert no_csrf.status_code == 403
    finally:
        reset_runtime_settings()


def test_business_website_sync_requires_a_configured_site(tmp_path, monkeypatch):
    database = tmp_path / "business-no-site.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    monkeypatch.delenv("ORINOCO_BUSINESS_WEBSITE_URL", raising=False)
    initialise_database(database)
    create_user(
        "businessadmin",
        "a-long-admin-password-789",
        role="admin",
        database_path=database,
    )
    reset_runtime_settings()
    try:
        with TestClient(app, base_url="https://testserver") as client:
            _sign_in(client, "businessadmin", "a-long-admin-password-789")
            response = client.post(
                "/api/admin/business/website/sync",
                headers={"X-CSRF-Token": _csrf(client)},
            )
        assert response.status_code == 400
        assert "Business website URL" in response.json()["detail"]
    finally:
        reset_runtime_settings()
