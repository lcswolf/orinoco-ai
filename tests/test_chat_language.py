"""Tests for deterministic Welsh/English turn-language selection."""

from orinoco.chat.context import (
    build_identity_guidance,
    detect_explicit_language_request,
    detect_message_language,
)
from orinoco.identity import DEFAULT_IDENTITY


def test_detects_welsh_message_from_common_welsh_phrasing() -> None:
    message = "Shwmae Orinoco! Dw i'n hoffi siarad Cymraeg. Alli di ateb fi yn Gymraeg?"
    assert detect_message_language(message) == "cy"


def test_english_message_defaults_to_english_in_automatic_mode() -> None:
    assert detect_message_language("Hello Orinoco, how are you today?") == "en"


def test_explicit_english_request_overrides_detected_welsh() -> None:
    assert detect_explicit_language_request("Atebwch yn Saesneg os gwelwch yn dda.") == "en"


def test_explicit_welsh_request_in_english_is_honoured() -> None:
    assert detect_explicit_language_request("Can you answer me in Welsh?") == "cy"


def test_mentioning_welsh_without_request_is_not_an_override() -> None:
    assert detect_explicit_language_request("What does the Welsh word shwmae mean?") is None


def test_english_question_about_a_welsh_word_stays_english() -> None:
    assert detect_message_language("What does the Welsh word shwmae mean?") == "en"


def test_detects_short_common_welsh_greetings() -> None:
    assert detect_message_language("Helo, sut wyt ti?") == "cy"
    assert detect_message_language("Diolch yn fawr") == "cy"
    assert detect_message_language("Bore da") == "cy"


def test_detects_short_welsh_thanks_and_simple_questions() -> None:
    assert detect_message_language("Diolch!") == "cy"
    assert detect_message_language("Helo!") == "cy"
    assert detect_message_language("Wyt ti'n gallu helpu?") == "cy"



def test_explicit_welsh_request_written_in_welsh_is_honoured() -> None:
    assert detect_explicit_language_request(
        "Atebwch yn Gymraeg: Beth yw prifddinas Cymru?"
    ) == "cy"



def test_identity_guidance_uses_configured_facts_not_free_form_introduction() -> None:
    identity = {
        **DEFAULT_IDENTITY,
        "creator": "Wayne",
        "organisation": "Cymru Hosting",
        "purpose": "To help and support Cymru Hosting Customers",
        "introduction": "I'm Orinoco, a friendly personal AI assistant created by the Wayne team.",
        "core_personality": "Friendly and practical.",
    }

    guidance = build_identity_guidance(identity)

    assert "Creator: Wayne." in guidance
    assert "Organisation: Cymru Hosting." in guidance
    assert "Purpose: To help and support Cymru Hosting Customers" in guidance
    assert "Wayne team" not in guidance
    assert "personal AI assistant" not in guidance
    assert "Personality and style: Friendly and practical." in guidance
