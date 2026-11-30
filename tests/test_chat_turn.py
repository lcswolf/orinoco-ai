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


def test_run_chat_turn_includes_bounded_integration_reference_data(tmp_path):
    database = tmp_path / "turn-integration.sqlite3"
    initialise_database(database)
    user = create_user(
        "turnintegration", "a-long-test-password-123", database_path=database
    )
    captured = {}

    class CapturingClient:
        async def chat(self, messages):
            captured["messages"] = messages
            return "The linked server is running."

        async def aclose(self):
            return None

    memory_calls = []

    async def save_memories(client, user_id, history, latest):
        memory_calls.append((user_id, latest))
        return []

    async def exercise():
        return await run_chat_turn(
            user_id=user.id,
            message="Is my Minecraft server online?",
            conversation_id=None,
            web_search=False,
            database_path=database,
            additional_reference_sections=[
                "Live Panel state: running (untrusted provider data)."
            ],
            additional_system_guidance=(
                "Use only the attached customer-scoped snapshot; never guess."
            ),
            allow_auto_save_memories=False,
            memory_saver=save_memories,
            client_factory=CapturingClient,
            lock=asyncio.Lock(),
        )

    result = asyncio.run(exercise())
    reference_messages = [
        item for item in captured["messages"]
        if item["role"] == "assistant"
        and "ORINOCO REFERENCE NOTES" in item["content"]
    ]
    assert len(reference_messages) == 1
    assert "Live Panel state: running" in reference_messages[0]["content"]
    assert "untrusted reference data" in reference_messages[0]["content"]
    system_message = next(
        item for item in captured["messages"] if item["role"] == "system"
    )
    assert "Additional trusted application guidance" in system_message["content"]
    assert "never guess" in system_message["content"]
    assert result.answer == "The linked server is running."
    assert memory_calls == []
