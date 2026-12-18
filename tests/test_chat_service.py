"""Unit tests for the transport-neutral chat generation service."""

import asyncio

from orinoco.chat.service import generate_chat_answer


class FakeClient:
    def __init__(self, answer="A local answer."):
        self.answer = answer
        self.closed = False

    async def chat(self, messages):
        self.messages = messages
        return self.answer

    async def aclose(self):
        self.closed = True


def test_generation_service_runs_local_turn_and_closes_client():
    client = FakeClient()
    saved = []

    async def save_memories(client_arg, user_id, history, latest):
        saved.append((user_id, history, latest))
        return ["A safe saved fact."]

    async def exercise():
        return await generate_chat_answer(
            [{"role": "system", "content": "system"}, {"role": "user", "content": "hello"}],
            user_id=7,
            history=[{"role": "user", "content": "prior"}],
            latest="hello",
            auto_save_memories=True,
            memory_saver=save_memories,
            client_factory=lambda: client,
        )

    answer, memories = asyncio.run(exercise())
    assert answer == "A local answer."
    assert memories == ["A safe saved fact."]
    assert saved == [(7, [{"role": "user", "content": "prior"}], "hello")]
    assert client.closed is True


def test_generation_service_does_not_fail_reply_when_memory_saving_fails():
    client = FakeClient()

    async def fail_memory_save(*args, **kwargs):
        raise RuntimeError("test failure")

    async def exercise():
        return await generate_chat_answer(
            [{"role": "user", "content": "hello"}],
            user_id=12,
            history=[],
            latest="hello",
            auto_save_memories=True,
            memory_saver=fail_memory_save,
            client_factory=lambda: client,
        )

    answer, memories = asyncio.run(exercise())
    assert answer == "A local answer."
    assert memories == []
    assert client.closed is True


def test_generation_service_skips_memory_saving_when_disabled():
    client = FakeClient()

    async def should_not_run(*args, **kwargs):
        raise AssertionError("memory saver should be skipped")

    async def exercise():
        return await generate_chat_answer(
            [{"role": "user", "content": "hello"}],
            user_id=13,
            history=[],
            latest="hello",
            auto_save_memories=False,
            memory_saver=should_not_run,
            client_factory=lambda: client,
        )

    answer, memories = asyncio.run(exercise())
    assert answer == "A local answer."
    assert memories == []
    assert client.closed is True



def test_generation_service_forwards_effort_to_ollama_client():
    from orinoco.llm.ollama import OllamaClient

    class CapturingOllamaClient(OllamaClient):
        def __init__(self):
            self.effort = None
            self.last_metrics = None
            self.closed = False

        async def chat(
            self, messages, *, effort="standard",
            effort_reason="routine_support", effort_downgraded=False,
        ):
            self.effort = effort
            self.effort_reason = effort_reason
            self.effort_downgraded = effort_downgraded
            return "A deeper local answer."

        async def aclose(self):
            self.closed = True

    client = CapturingOllamaClient()

    async def exercise():
        return await generate_chat_answer(
            [{"role": "user", "content": "Explain this"}],
            user_id=7,
            history=[],
            latest="Explain this",
            auto_save_memories=False,
            memory_saver=lambda *_args: asyncio.sleep(0, result=[]),
            client_factory=lambda: client,
            effort="deep",
        )

    answer, memories = asyncio.run(exercise())
    assert answer == "A deeper local answer."
    assert memories == []
    assert client.effort == "deep"
    assert client.effort_reason == "routine_support"
    assert client.effort_downgraded is False
    assert client.closed is True
