"""Tests for transport-neutral chat turn orchestration."""

import asyncio

from orinoco.chat.turn import run_chat_turn
from orinoco.db import create_user, get_conversation, initialise_database


class FakeClient:
    async def chat(self, messages):
        assert messages[-1]["role"] == "user"
        return "A persisted Orinoco answer."

    async def aclose(self):
        return None


def test_run_chat_turn_builds_context_and_persists_exchange(tmp_path):
    database = tmp_path / "turn.sqlite3"
    initialise_database(database)
    user = create_user("turnuser", "a-long-test-password-123", database_path=database)
    memory_calls = []

    async def save_memories(client, user_id, history, latest):
        memory_calls.append((user_id, latest))
        return []

    async def exercise():
        return await run_chat_turn(
            user_id=user.id,
            message="Hello from a transport.",
            conversation_id=None,
            web_search=False,
            database_path=database,
            memory_saver=save_memories,
            client_factory=FakeClient,
            lock=asyncio.Lock(),
        )

    result = asyncio.run(exercise())
    conversation = get_conversation(user.id, result.conversation_id, database_path=database)
    assert result.answer == "A persisted Orinoco answer."
    assert result.saved_memories == []
    assert result.web_sources == []
    assert conversation is not None
    assert [item["role"] for item in conversation["messages"]] == ["user", "assistant"]
    assert memory_calls == [(user.id, "Hello from a transport.")]


def test_run_chat_turn_includes_optional_provider_reference(tmp_path):
    database = tmp_path / "turn-reference.sqlite3"
    initialise_database(database)
    user = create_user("turnreference", "a-long-test-password-123", database_path=database)

    class ReferenceClient:
        async def chat(self, messages):
            reference = next(
                message["content"]
                for message in messages
                if message["role"] == "assistant"
                and "ORINOCO REFERENCE NOTES" in message["content"]
            )
            assert "Pterodactyl reference for this account" in reference
            return "Your server is online."

        async def aclose(self):
            return None

    async def save_memories(client, user_id, history, latest):
        return []

    async def exercise():
        return await run_chat_turn(
            user_id=user.id,
            message="Is my server online?",
            conversation_id=None,
            web_search=False,
            database_path=database,
            reference_context="Pterodactyl reference for this account",
            memory_saver=save_memories,
            client_factory=ReferenceClient,
            lock=asyncio.Lock(),
        )

    result = asyncio.run(exercise())
    assert result.answer == "Your server is online."
