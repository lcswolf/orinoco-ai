"""Tests for deterministic, source-backed game FAQ answers."""
from orinoco.game_knowledge.faq import lookup_game_answer


def test_bedrock_fire_spread_question_gets_correct_local_command():
    answer = lookup_game_answer(
        "Can you give me the command to turn off fire spread in Minecraft Bedrock?"
    )
    assert answer is not None
    assert "/gamerule dofiretick false" in answer
    assert "/gamerule dofiretick true" in answer
    assert "Source:" not in answer


def test_bedrock_fire_spread_answer_supports_welsh():
    answer = lookup_game_answer(
        "Sut mae atal fire spread yn Minecraft Bedrock?", language="cy"
    )
    assert answer is not None
    assert "/gamerule dofiretick false" in answer
    assert "Ffynhonnell:" not in answer


def test_unknown_or_ambiguous_game_question_falls_through():
    assert lookup_game_answer("How do I stop fire in Minecraft?") is None
    assert lookup_game_answer("How do I disable fire spread in Rust?") is None
    assert lookup_game_answer("How do I disable fire spread?") is None



def test_common_bedrock_gamerules_are_available_locally():
    cases = {
        "How do I keep inventory in Minecraft Bedrock?": "/gamerule keepinventory true",
        "How do I stop mob spawning in Minecraft Bedrock?": "/gamerule domobspawning false",
        "How do I stop the weather cycle in Minecraft Bedrock?": "/gamerule doweathercycle false",
        "How do I freeze the day night cycle in Minecraft Bedrock?": "/gamerule dodaylightcycle false",
        "How do I turn off PvP in Minecraft Bedrock?": "/gamerule pvp false",
        "How do I show coordinates in Minecraft Bedrock?": "/gamerule showcoordinates true",
    }
    for question, command in cases.items():
        answer = lookup_game_answer(question)
        assert answer is not None
        assert command in answer

def test_rust_time_question_returns_server_commands_directly():
    answer = lookup_game_answer("What command changes the time in a Rust server?")
    assert answer is not None
    assert "`env.time 12`" in answer
    assert "`env.time 0`" in answer
    assert "`env.progresstime false`" in answer
    assert "`env.progresstime true`" in answer
    assert "admin permissions required" in answer
    assert "Source:" not in answer

def test_rust_time_question_supports_welsh():
    answer = lookup_game_answer("Sut mae newid yr amser mewn gweinydd Rust?", language="cy")
    assert answer is not None
    assert "`env.time 12`" in answer
    assert "`env.progresstime false`" in answer
