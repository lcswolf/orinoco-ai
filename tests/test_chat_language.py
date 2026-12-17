"""Tests for deterministic Welsh/English turn-language selection."""

from orinoco.chat.context import (
    SYSTEM_PROMPT,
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

def test_detects_the_real_world_shwmae_greeting_even_with_nonstandard_welsh() -> None:
    assert detect_message_language("Shwmae Orinoco! Cymraeg yw mi'n dda!") == "cy"




def test_detects_short_welsh_thanks_and_simple_questions() -> None:
    assert detect_message_language("Diolch!") == "cy"
    assert detect_message_language("Helo!") == "cy"
    assert detect_message_language("Wyt ti'n gallu helpu?") == "cy"



def test_explicit_welsh_request_written_in_welsh_is_honoured() -> None:
    assert detect_explicit_language_request(
        "Atebwch yn Gymraeg: Beth yw prifddinas Cymru?"
    ) == "cy"



def test_identity_guidance_uses_greeting_only_as_wording_not_as_factual_identity() -> None:
    identity = {
        **DEFAULT_IDENTITY,
        "creator": "Wayne",
        "organisation": "Cymru Hosting",
        "purpose": "To help and support Cymru Hosting Customers",
        "introduction": "Hello! my little nugget What can I help you with today?",
        "core_personality": "Friendly and practical.",
    }

    guidance = build_identity_guidance(identity)

    assert "Creator: Wayne." in guidance
    assert "Organisation: Cymru Hosting." in guidance
    assert "Purpose: To help and support Cymru Hosting Customers" in guidance
    assert "Configured greeting wording: Hello! my little nugget What can I help you with today?" in guidance
    assert "Use this wording for a greeting" in guidance
    assert "Personality and style: Friendly and practical." in guidance

def test_english_sentence_with_welsh_names_and_diacritics_stays_english() -> None:
    assert detect_message_language(
        "Please write a sentence using Llŷr, Siân and Ceredigion."
    ) == "en"


def test_welsh_specific_vocabulary_in_a_short_turn_is_detected() -> None:
    assert detect_message_language("Dŵr") == "cy"
    assert detect_message_language("Mae'r dŵr yn oer.") == "cy"


def test_welsh_english_code_switch_uses_welsh_when_welsh_is_predominant() -> None:
    assert detect_message_language(
        "Dw i'n gweithio ar Orinoco. Can you help me?"
    ) == "cy"


def test_english_code_switch_with_welsh_name_stays_english() -> None:
    assert detect_message_language(
        "Can you explain the name Llŷr in English?"
    ) == "en"


def test_explicit_language_request_can_be_a_short_language_label() -> None:
    assert detect_explicit_language_request("Cymraeg, os gwelwch yn dda!") == "cy"
    assert detect_explicit_language_request("English please.") == "en"


def test_explicit_language_request_handles_long_whitespace_without_regex_backtracking() -> None:
    message = "Please answer" + (" " * 500) + "in Welsh."
    assert detect_explicit_language_request(message) == "cy"


def test_explicit_request_not_triggered_by_negative_instruction() -> None:
    assert detect_explicit_language_request("Please do not answer in Welsh.") is None




def test_base_system_prompt_is_direct_and_keeps_language_and_identity_rules() -> None:
    assert "Welsh and English" in SYSTEM_PROMPT
    assert "active administrator identity settings" in SYSTEM_PROMPT
    assert "finished answer" in SYSTEM_PROMPT
    assert "Never narrate your response-writing process" in SYSTEM_PROMPT
    assert "I should respond" in SYSTEM_PROMPT
    assert "one short, natural sentence" in SYSTEM_PROMPT
    assert "idiomatic, grammatical Welsh" in SYSTEM_PROMPT
    assert "correct mutations and natural word order" in SYSTEM_PROMPT
    assert "a greeting or casual conversation is not a sales opportunity" in SYSTEM_PROMPT
    assert "Do not turn a greeting into a business advert" in SYSTEM_PROMPT
    assert "describe your broad assistant capabilities" in SYSTEM_PROMPT
    assert "Do not list or promote hosting services unless the user asks about hosting" in SYSTEM_PROMPT
    assert "Do not repeat earlier assistant wording" in SYSTEM_PROMPT
    assert "current turn language requirement" not in SYSTEM_PROMPT.casefold()


def test_customer_hosting_terminology_uses_cymru_game_panel_branding():
    assert '"Cymru Hosting Game Panel"' in SYSTEM_PROMPT
    assert "Never call it Pterodactyl" in SYSTEM_PROMPT
    assert '"Egg" or "Nest"' in SYSTEM_PROMPT
    assert "game server install script" in SYSTEM_PROMPT
