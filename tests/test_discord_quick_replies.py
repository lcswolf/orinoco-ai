"""Tests for deterministic Discord fast-path replies."""
from orinoco.discord.quick_replies import quick_reply_for_message


def test_greetings_are_answered_without_ai_in_english_and_welsh():
    assert "Hello!" in quick_reply_for_message("Hello!")
    assert "Good morning!" in quick_reply_for_message("  GOOD MORNING  ")
    assert "Shwmae!" in quick_reply_for_message("Shwmae!")
    assert "Bore da!" in quick_reply_for_message("Bore da.")


def test_thanks_are_answered_without_ai_in_english_and_welsh():
    assert "welcome" in quick_reply_for_message("Thanks!")
    assert "Croeso" in quick_reply_for_message("Diolch yn fawr!")


def test_help_is_static_and_lists_existing_discord_commands():
    reply = quick_reply_for_message("help")
    assert reply is not None
    assert "/link" in reply
    assert "/servers" in reply
    assert "/server" in reply
    welsh = quick_reply_for_message("cymorth")
    assert welsh is not None
    assert "/link" in welsh


def test_non_exact_or_contextual_messages_are_left_for_ai():
    for message in (
        "hello, can you help me fix my Minecraft server?",
        "thanks, but why is my server offline?",
        "hey what does this error mean?",
        "I need help",
        "is Orinoco healthy?",
        "",
        "   ",
    ):
        assert quick_reply_for_message(message) is None


def test_quick_reply_input_is_bounded_and_type_checked():
    assert quick_reply_for_message("x" * 1801) is None
    assert quick_reply_for_message(None) is None
