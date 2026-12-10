"""Regression tests for business catalogue context in Discord-style chat turns."""

import asyncio

from orinoco.business.context import BusinessContext, is_business_question
from orinoco.chat import context as chat_context
from orinoco.db import create_user, initialise_database
from orinoco.runtime_settings import reset_runtime_settings


def _database(tmp_path, monkeypatch):
    database = tmp_path / "business-chat-context.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    monkeypatch.setenv("AUTO_SAVE_MEMORIES", "false")
    initialise_database(database)
    user = create_user("businesschat", "a-long-test-password-123", database_path=database)
    reset_runtime_settings()
    return database, user


def test_cpanel_plan_question_is_recognised_as_business_question():
    assert is_business_question("list cPanel plans")
    assert is_business_question("What cPanel hosting do you offer?")
    assert not is_business_question("Can you help me configure cPanel on my own server?")


def test_transport_guidance_does_not_suppress_public_business_context(tmp_path, monkeypatch):
    database, user = _database(tmp_path, monkeypatch)
    calls = []

    async def business_context(message, *, database_path):
        calls.append((message, database_path))
        return BusinessContext(
            section="Verified public WHMCS catalogue: cPanel Starter — GBP 3.00 per month.",
            sources=[{
                "title": "cPanel Starter",
                "url": "https://billing.example.org/cart.php?a=add&pid=7",
                "source_type": "whmcs",
            }],
        )

    monkeypatch.setattr(chat_context, "build_business_context", business_context)
    try:
        result = asyncio.run(chat_context.build_chat_context(
            user_id=user.id,
            message="list cPanel plans",
            conversation_id=None,
            web_search=False,
            database_path=database,
            additional_system_guidance="Discord transport capability guidance.",
        ))
        assert calls == [("list cPanel plans", database)]
        assert any("Verified public WHMCS catalogue" in item["content"] for item in result.messages)
        assert result.business_sources[0]["title"] == "cPanel Starter"
    finally:
        reset_runtime_settings()


def test_private_integration_reference_excludes_shared_business_context(tmp_path, monkeypatch):
    database, user = _database(tmp_path, monkeypatch)
    calls = []

    async def business_context(message, *, database_path):
        calls.append(message)
        return BusinessContext(section="Public catalogue", sources=[])

    monkeypatch.setattr(chat_context, "build_business_context", business_context)
    try:
        result = asyncio.run(chat_context.build_chat_context(
            user_id=user.id,
            message="list cPanel plans",
            conversation_id=None,
            web_search=False,
            database_path=database,
            additional_reference_sections=["Private customer server data."],
            additional_system_guidance="Discord transport capability guidance.",
        ))
        assert calls == []
        assert not any("Public catalogue" in item["content"] for item in result.messages)
        assert any("Private customer server data" in item["content"] for item in result.messages)
    finally:
        reset_runtime_settings()
