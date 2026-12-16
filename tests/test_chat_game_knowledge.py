"""Tests for deterministic game FAQ routing through chat turns."""
import asyncio
from types import SimpleNamespace

from orinoco.chat import turn as chat_turn
from orinoco.chat.turn import run_chat_turn


def test_known_bedrock_command_bypasses_model_without_source_link(tmp_path, monkeypatch):
    database = tmp_path / "game-faq.sqlite3"
    from orinoco.db import initialise_database, create_user
    initialise_database(database)
    user = create_user("gamefaq", "a-long-test-password-123", database_path=database)

    async def fake_context(**_kwargs):
        return SimpleNamespace(
            preferences={"language": "auto", "auto_save_memories": True},
            answer_cache_eligible=False,
            web_sources=[],
            business_sources=[],
            history=[],
            messages=[{"role": "system", "content": "test"}],
        )

    monkeypatch.setattr(chat_turn, "build_chat_context", fake_context)
    monkeypatch.setattr(
        chat_turn, "get_active_identity",
        lambda **_kwargs: {"organisation": "Cymru Hosting"},
    )

    class UnexpectedClient:
        def __init__(self):
            raise AssertionError("A curated game FAQ must not call local inference")

    async def exercise():
        return await run_chat_turn(
            user_id=user.id,
            message="Can you give me the command to turn off fire spread in Minecraft Bedrock?",
            conversation_id=None,
            web_search=False,
            database_path=database,
            client_factory=UnexpectedClient,
            lock=asyncio.Lock(),
        )

    result = asyncio.run(exercise())
    assert "/gamerule dofiretick false" in result.answer
    assert "Source:" not in result.answer
    assert result.web_sources == []
    assert result.saved_memories == []


def test_known_rust_server_config_answer_bypasses_model(tmp_path, monkeypatch):
    database = tmp_path / "rust-faq.sqlite3"
    from orinoco.db import initialise_database, create_user
    initialise_database(database)
    user = create_user("rustfaq", "a-long-test-password-123", database_path=database)

    async def fake_context(**_kwargs):
        return SimpleNamespace(
            preferences={"language": "en", "auto_save_memories": True},
            answer_cache_eligible=False,
            web_sources=[],
            business_sources=[],
            history=[],
            messages=[{"role": "system", "content": "test"}],
        )

    monkeypatch.setattr(chat_turn, "build_chat_context", fake_context)
    monkeypatch.setattr(
        chat_turn, "get_active_identity",
        lambda **_kwargs: {"organisation": "Cymru Hosting"},
    )

    class UnexpectedClient:
        def __init__(self):
            raise AssertionError("A curated Rust FAQ must not call local inference")

    async def exercise():
        return await run_chat_turn(
            user_id=user.id,
            message="Where is the Rust server.cfg file?",
            conversation_id=None,
            web_search=False,
            database_path=database,
            client_factory=UnexpectedClient,
            lock=asyncio.Lock(),
        )

    result = asyncio.run(exercise())
    assert "rust/server/<server.identity>/cfg/server.cfg" in result.answer
    assert "Source: https://wiki.facepunch.com/rust/creating-a-server" in result.answer
    assert result.web_sources == []
    assert result.saved_memories == []
