"""Tests for deterministic, source-backed game FAQ answers."""
from orinoco.game_knowledge.faq import lookup_game_answer


def test_bedrock_fire_spread_question_gets_correct_local_command():
    answer = lookup_game_answer(
        "Can you give me the command to turn off fire spread in Minecraft Bedrock?"
    )
    assert answer is not None
    assert "/gamerule dofiretick false" in answer
    assert "/gamerule dofiretick true" in answer
    assert "learn.microsoft.com" in answer


def test_bedrock_fire_spread_answer_supports_welsh():
    answer = lookup_game_answer(
        "Sut mae atal fire spread yn Minecraft Bedrock?", language="cy"
    )
    assert answer is not None
    assert "/gamerule dofiretick false" in answer
    assert "Ffynhonnell:" in answer


def test_unknown_or_ambiguous_game_question_falls_through():
    assert lookup_game_answer("How do I stop fire in Minecraft?") is None
    assert lookup_game_answer("How do I disable fire spread in Rust?") is None
    assert lookup_game_answer("How do I disable fire spread?") is None
