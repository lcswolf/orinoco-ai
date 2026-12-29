"""Failure-injection tests for the Ask Orinoco generation and delivery boundaries."""

import asyncio

import pytest

from orinoco.discord.support_delivery import deliver_support_answer
from orinoco.discord.support_generation import generate_support_answer


def test_generation_boundary_passes_exact_context_to_chat_turn():
    calls = []

    async def run_chat_turn(**kwargs):
        calls.append(kwargs)
        return {"answer": "Test support answer"}

    result = asyncio.run(generate_support_answer(
        run_chat_turn=run_chat_turn,
        user_id=42,
        message="Why is my server starting?",
        conversation_id=None,
        web_search=False,
    ))

    assert result == {"answer": "Test support answer"}
    assert calls == [{
        "user_id": 42,
        "message": "Why is my server starting?",
        "conversation_id": None,
        "web_search": False,
    }]


def test_generation_boundary_propagates_model_failure_without_retry():
    calls = 0

    async def failing_chat_turn(**kwargs):
        nonlocal calls
        calls += 1
        raise RuntimeError("private model/provider detail")

    with pytest.raises(RuntimeError):
        asyncio.run(generate_support_answer(
            run_chat_turn=failing_chat_turn,
            user_id=42,
            message="Help",
        ))
    assert calls == 1


def test_delivery_boundary_sends_one_ephemeral_answer():
    class Followup:
        def __init__(self):
            self.calls = []

        async def send(self, content, *, ephemeral):
            self.calls.append((content, ephemeral))
            return "sent"

    class Interaction:
        def __init__(self):
            self.followup = Followup()

    interaction = Interaction()
    result = asyncio.run(deliver_support_answer(
        interaction=interaction,
        content="Here is the verified status.",
    ))

    assert result == "sent"
    assert interaction.followup.calls == [("Here is the verified status.", True)]


def test_delivery_boundary_propagates_ambiguous_delivery_failure():
    class Followup:
        async def send(self, content, *, ephemeral):
            raise TimeoutError("delivery outcome is ambiguous")

    class Interaction:
        followup = Followup()

    with pytest.raises(TimeoutError):
        asyncio.run(deliver_support_answer(
            interaction=Interaction(),
            content="A single support answer.",
        ))


def test_delivery_rejects_empty_answer_before_discord_call():
    class Interaction:
        followup = None

    with pytest.raises(ValueError):
        asyncio.run(deliver_support_answer(
            interaction=Interaction(),
            content="  ",
        ))
