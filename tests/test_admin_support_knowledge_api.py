"""Administrator API tests for the shared support knowledge lifecycle."""

from fastapi.testclient import TestClient

from orinoco.db import create_user, initialise_database
from orinoco.game_knowledge.knowledge_base import lookup_approved_answer, upsert_entry
from orinoco.main import app


def _csrf(client: TestClient) -> str:
    return client.get("/api/auth/csrf").json()["csrf_token"]


def _sign_in(client: TestClient, username: str, password: str) -> None:
    response = client.post(
        "/api/auth/login",
        headers={"X-CSRF-Token": _csrf(client)},
        json={"username": username, "password": password},
    )
    assert response.status_code == 200


def _entry(entry_id: str, question: str) -> dict[str, object]:
    return {
        "question_variants": [question],
        "answer": "Open the server in Cymru Hosting Game Panel and select Restart.",
        "category": "game_panel",
        "language": "en",
        "source_url": "https://docs.cymru-hosting.example/game-panel/restart",
        "source_title": "Game Panel restart guide",
        "approved": False,
        "enabled": True,
    }


def test_support_knowledge_api_is_admin_only_and_csrf_protected(tmp_path, monkeypatch):
    database = tmp_path / "support-knowledge.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    initialise_database(database)
    create_user("knowledgeadmin", "a-long-admin-password-123", role="admin", database_path=database)
    create_user("knowledgeuser", "a-long-user-password-456", database_path=database)

    with TestClient(app, base_url="https://testserver") as client:
        anonymous = client.get("/api/admin/knowledge")
        anonymous_metrics = client.get("/api/admin/knowledge/metrics")
        _sign_in(client, "knowledgeuser", "a-long-user-password-456")
        ordinary_user = client.get("/api/admin/knowledge")
        ordinary_metrics = client.get("/api/admin/knowledge/metrics")
        forbidden_write = client.put(
            "/api/admin/knowledge/restart",
            headers={"X-CSRF-Token": _csrf(client)},
            json=_entry("restart", "How do I restart a game server?"),
        )
        _sign_in(client, "knowledgeadmin", "a-long-admin-password-123")
        missing_csrf = client.put(
            "/api/admin/knowledge/restart",
            json=_entry("restart", "How do I restart a game server?"),
        )
        saved = client.put(
            "/api/admin/knowledge/restart",
            headers={"X-CSRF-Token": _csrf(client)},
            json=_entry("restart", "How do I restart a game server?"),
        )
        pending = client.get("/api/admin/knowledge?status=pending")
        metrics = client.get("/api/admin/knowledge/metrics")

    assert anonymous.status_code in {401, 403}
    assert anonymous_metrics.status_code in {401, 403}
    assert ordinary_user.status_code == 403
    assert ordinary_metrics.status_code == 403
    assert forbidden_write.status_code == 403
    assert missing_csrf.status_code == 403
    assert saved.status_code == 200
    assert saved.json()["entry"]["approved"] is False
    assert pending.status_code == 200
    assert [item["entry_id"] for item in pending.json()["entries"]] == ["restart"]
    assert metrics.status_code == 200
    assert metrics.json()["total_lookups"] == 0
    assert lookup_approved_answer(
        "How do I restart a game server?", language="en", database_path=database
    ) is None


def test_admin_can_approve_disable_and_delete_support_knowledge(tmp_path, monkeypatch):
    database = tmp_path / "support-knowledge-state.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    initialise_database(database)
    create_user("knowledgeadmin", "a-long-admin-password-123", role="admin", database_path=database)

    with TestClient(app, base_url="https://testserver") as client:
        _sign_in(client, "knowledgeadmin", "a-long-admin-password-123")
        saved = client.put(
            "/api/admin/knowledge/restart",
            headers={"X-CSRF-Token": _csrf(client)},
            json=_entry("restart", "How do I restart a game server?"),
        )
        approved = client.patch(
            "/api/admin/knowledge/restart/state",
            headers={"X-CSRF-Token": _csrf(client)},
            json={"approved": True},
        )
        approved_answer = lookup_approved_answer(
            "How do I restart a game server?", language="en", database_path=database
        )
        disabled = client.patch(
            "/api/admin/knowledge/restart/state",
            headers={"X-CSRF-Token": _csrf(client)},
            json={"enabled": False},
        )
        disabled_answer = lookup_approved_answer(
            "How do I restart a game server?", language="en", database_path=database
        )
        deleted = client.delete(
            "/api/admin/knowledge/restart",
            headers={"X-CSRF-Token": _csrf(client)},
        )
        missing = client.delete(
            "/api/admin/knowledge/restart",
            headers={"X-CSRF-Token": _csrf(client)},
        )

    assert saved.status_code == 200
    assert approved.status_code == 200
    assert approved_answer and "Cymru Hosting Game Panel" in approved_answer
    assert disabled.status_code == 200
    assert disabled_answer is None
    assert deleted.status_code == 200
    assert missing.status_code == 404


def test_support_knowledge_rejects_duplicate_variants_and_bad_source(tmp_path, monkeypatch):
    database = tmp_path / "support-knowledge-validation.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    initialise_database(database)
    create_user("knowledgeadmin", "a-long-admin-password-123", role="admin", database_path=database)

    with TestClient(app, base_url="https://testserver") as client:
        _sign_in(client, "knowledgeadmin", "a-long-admin-password-123")
        first = client.put(
            "/api/admin/knowledge/first",
            headers={"X-CSRF-Token": _csrf(client)},
            json=_entry("first", "How do I restart a game server?"),
        )
        duplicate = client.put(
            "/api/admin/knowledge/second",
            headers={"X-CSRF-Token": _csrf(client)},
            json=_entry("second", "How do I restart a game server?"),
        )
        invalid_payload = _entry("invalid", "How do I start a game server?")
        invalid_payload["source_url"] = "http://unsafe.example"
        invalid = client.put(
            "/api/admin/knowledge/invalid",
            headers={"X-CSRF-Token": _csrf(client)},
            json=invalid_payload,
        )

    assert first.status_code == 200
    assert duplicate.status_code == 409
    assert invalid.status_code == 422


def test_editing_support_knowledge_preserves_expiry_until_explicitly_cleared(tmp_path, monkeypatch):
    database = tmp_path / "support-knowledge-expiry.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    initialise_database(database)
    create_user("knowledgeadmin", "a-long-admin-password-123", role="admin", database_path=database)

    payload = _entry("temporary", "When does this support answer expire?")
    payload["ttl_seconds"] = 3600
    with TestClient(app, base_url="https://testserver") as client:
        _sign_in(client, "knowledgeadmin", "a-long-admin-password-123")
        created = client.put(
            "/api/admin/knowledge/temporary",
            headers={"X-CSRF-Token": _csrf(client)},
            json=payload,
        )
        original_expiry = created.json()["entry"]["expires_at"]
        edit_payload = _entry("temporary", "When does this support answer expire?")
        edited = client.put(
            "/api/admin/knowledge/temporary",
            headers={"X-CSRF-Token": _csrf(client)},
            json=edit_payload,
        )
        preserved_expiry = edited.json()["entry"]["expires_at"]
        clear_payload = _entry("temporary", "When does this support answer expire?")
        clear_payload["clear_expiry"] = True
        cleared = client.put(
            "/api/admin/knowledge/temporary",
            headers={"X-CSRF-Token": _csrf(client)},
            json=clear_payload,
        )

    assert created.status_code == 200
    assert original_expiry is not None
    assert edited.status_code == 200
    assert preserved_expiry == original_expiry
    assert cleared.status_code == 200
    assert cleared.json()["entry"]["expires_at"] is None


def test_support_source_verification_is_admin_and_csrf_protected(tmp_path, monkeypatch):
    database = tmp_path / "support-verification.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    initialise_database(database)
    create_user("verifyadmin", "a-long-admin-password-123", role="admin", database_path=database)
    create_user("verifyuser", "a-long-user-password-456", database_path=database)

    with TestClient(app, base_url="https://testserver") as client:
        _sign_in(client, "verifyuser", "a-long-user-password-456")
        forbidden = client.post(
            "/api/admin/knowledge/restart/verify",
            headers={"X-CSRF-Token": _csrf(client)},
        )
        _sign_in(client, "verifyadmin", "a-long-admin-password-123")
        missing_csrf = client.post("/api/admin/knowledge/restart/verify")
        saved = client.put(
            "/api/admin/knowledge/restart",
            headers={"X-CSRF-Token": _csrf(client)},
            json=_entry("restart", "How do I restart a game server?"),
        )
        verified = client.post(
            "/api/admin/knowledge/restart/verify",
            headers={"X-CSRF-Token": _csrf(client)},
        )
        listed = client.get("/api/admin/knowledge")

    assert forbidden.status_code == 403
    assert missing_csrf.status_code == 403
    assert saved.status_code == 200
    assert verified.status_code == 200
    assert verified.json()["verified_at"] > 0
    assert listed.status_code == 200
    assert listed.json()["entries"][0]["last_verified_at"] == verified.json()["verified_at"]


def test_support_knowledge_admin_screen_shows_verification_metadata(tmp_path, monkeypatch):
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(tmp_path / "support-screen.sqlite3"))
    with TestClient(app, base_url="https://testserver") as client:
        page = client.get("/")
        script = client.get("/static/app.js")

    assert page.status_code == 200
    assert script.status_code == 200
    assert "Last verified:" in script.text
    assert "Mark source verified" in script.text
    assert "Verify &amp; renew expiry" in script.text or "Verify & renew expiry" in script.text
    assert "Review needed" in page.text
    assert "Saving changes to an existing answer returns it to Awaiting approval" in page.text
    assert "Approve and publish immediately (new entries only)" in page.text
    assert 'document.getElementById("support-knowledge-approved").disabled = false' in script.text
    assert "updateSupportKnowledgeFreshnessState();" in script.text
    assert 'document.getElementById("support-knowledge-approved").disabled = true' in script.text


def test_admin_volatile_knowledge_requires_review_before_serving(tmp_path, monkeypatch):
    database = tmp_path / "support-knowledge-volatile.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    initialise_database(database)
    create_user("freshnessadmin", "a-long-admin-password-123", role="admin", database_path=database)

    payload = _entry("latest-version", "What is the latest Minecraft Java version?")
    payload.update({
        "approved": True,
        "freshness_class": "volatile",
        "ttl_seconds": 3600,
    })
    with TestClient(app, base_url="https://testserver") as client:
        _sign_in(client, "freshnessadmin", "a-long-admin-password-123")
        saved = client.put(
            "/api/admin/knowledge/latest-version",
            headers={"X-CSRF-Token": _csrf(client)},
            json=payload,
        )
        before_review = lookup_approved_answer(
            "What is the latest Minecraft Java version?",
            language="en",
            database_path=database,
        )
        review_list = client.get("/api/admin/knowledge?status=review")
        verified = client.post(
            "/api/admin/knowledge/latest-version/verify",
            headers={"X-CSRF-Token": _csrf(client)},
        )
        after_review = lookup_approved_answer(
            "What is the latest Minecraft Java version?",
            language="en",
            database_path=database,
        )
        listed = client.get("/api/admin/knowledge")

    assert saved.status_code == 200
    assert saved.json()["entry"]["freshness_class"] == "volatile"
    assert before_review is None
    assert review_list.status_code == 200
    assert review_list.json()["entries"][0]["review_needed"] is True
    assert verified.status_code == 200
    assert after_review and "Restart" in after_review
    assert listed.json()["entries"][0]["review_needed"] is False


def test_admin_volatile_knowledge_cannot_be_created_without_expiry(tmp_path, monkeypatch):
    database = tmp_path / "support-knowledge-no-expiry.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    initialise_database(database)
    create_user("freshnessadmin", "a-long-admin-password-123", role="admin", database_path=database)
    payload = _entry("latest-version", "What is the latest Minecraft Java version?")
    payload.update({"approved": True, "freshness_class": "volatile"})

    with TestClient(app, base_url="https://testserver") as client:
        _sign_in(client, "freshnessadmin", "a-long-admin-password-123")
        saved = client.put(
            "/api/admin/knowledge/latest-version",
            headers={"X-CSRF-Token": _csrf(client)},
            json=payload,
        )

    assert saved.status_code == 422


def test_support_knowledge_admin_search_filters_all_entry_fields(tmp_path, monkeypatch):
    database = tmp_path / "support-knowledge-search.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    initialise_database(database)
    create_user("knowledgeadmin", "a-long-admin-password-123", role="admin", database_path=database)
    with TestClient(app, base_url="https://testserver") as client:
        _sign_in(client, "knowledgeadmin", "a-long-admin-password-123")
        for entry_id, question in (
            ("minecraft", "How do I restart Minecraft?"),
            ("rust", "How do I install Rust plugins?"),
        ):
            payload = _entry(entry_id, question)
            payload["source_title"] = "Rust plugin documentation" if entry_id == "rust" else "Minecraft guide"
            response = client.put(
                f"/api/admin/knowledge/{entry_id}",
                headers={"X-CSRF-Token": _csrf(client)}, json=payload,
            )
            assert response.status_code == 200
        matches = client.get("/api/admin/knowledge?search=RUST%20PLUGIN")
        invalid = client.get("/api/admin/knowledge?search=" + ("x" * 121))
    assert matches.status_code == 200
    assert [item["entry_id"] for item in matches.json()["entries"]] == ["rust"]
    assert invalid.status_code == 422


def test_support_knowledge_admin_lists_and_edits_entries_beyond_legacy_200_limit(tmp_path, monkeypatch):
    database = tmp_path / "support-knowledge-large-list.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    initialise_database(database)
    create_user("knowledgeadmin", "a-long-admin-password-123", role="admin", database_path=database)

    # Put the target entry first so it falls outside the former newest-200
    # read-back window after 205 newer records are added.
    upsert_entry(
        "older-entry",
        question_variants=["How do I find the older support entry?"],
        answer="Original answer.",
        category="game_panel",
        language="en",
        source_url="https://docs.cymru-hosting.example/older",
        source_title="Older guide",
        approved=False,
        enabled=True,
        database_path=database,
    )
    for index in range(205):
        upsert_entry(
            f"newer-{index:03d}",
            question_variants=[f"What is support topic number {index}?"],
            answer=f"Answer {index}.",
            category="game_panel",
            language="en",
            source_url="https://docs.cymru-hosting.example/topic",
            source_title="Support guide",
            approved=False,
            enabled=True,
            database_path=database,
        )

    with TestClient(app, base_url="https://testserver") as client:
        _sign_in(client, "knowledgeadmin", "a-long-admin-password-123")
        full_list = client.get("/api/admin/knowledge?limit=1000")
        updated_payload = _entry("older-entry", "How do I find the older support entry?")
        updated_payload["answer"] = "Updated answer for the older entry."
        updated = client.put(
            "/api/admin/knowledge/older-entry",
            headers={"X-CSRF-Token": _csrf(client)},
            json=updated_payload,
        )

    assert full_list.status_code == 200
    assert len(full_list.json()["entries"]) == 206
    assert updated.status_code == 200
    assert updated.json()["entry"]["entry_id"] == "older-entry"
    assert updated.json()["entry"]["answer"] == "Updated answer for the older entry."
