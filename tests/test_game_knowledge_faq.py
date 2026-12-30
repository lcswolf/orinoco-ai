"""Tests for deterministic, source-backed game FAQ answers."""
from orinoco.game_knowledge.faq import lookup_game_answer, _normalise


def test_faq_normalisation_preserves_welsh_diacritics():
    assert _normalise("tân") == "tân"
    assert _normalise("ŷ") == "ŷ"
    assert _normalise("tân") != _normalise("tan")


def test_faq_normalisation_handles_unicode_case_and_punctuation():
    assert _normalise("  TÂN—ŷ!  ") == "tân ŷ"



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
    assert "Source: https://wiki.facepunch.com/rust/useful_commands" in answer

def test_rust_time_question_supports_welsh():
    answer = lookup_game_answer("Sut mae newid yr amser mewn gweinydd Rust?", language="cy")
    assert answer is not None
    assert "`env.time 12`" in answer
    assert "`env.progresstime false`" in answer
    assert "Ffynhonnell: https://wiki.facepunch.com/rust/useful_commands" in answer


def test_rust_server_cfg_answer_explains_standard_path_and_precedence():
    answer = lookup_game_answer("Where is the Rust server.cfg file?")
    assert answer is not None
    assert "rust/server/<server.identity>/cfg/server.cfg" in answer
    assert "takes priority over command-line settings" in answer
    assert "Source: https://wiki.facepunch.com/rust/creating-a-server" in answer


def test_rust_server_settings_answer_includes_only_requested_values():
    answer = lookup_game_answer("How do I change the max players on my Rust server?")
    assert answer is not None
    assert "`server.maxplayers 50`" in answer
    assert "server.hostname" not in answer
    assert "back up" in answer.lower()


def test_rust_ports_answer_distinguishes_query_and_rcon_transport():
    answer = lookup_game_answer("My Rust server is not showing in the server browser")
    assert answer is not None
    assert "server.port" in answer and "server.queryport" in answer
    assert "UDP" in answer
    assert "RCON uses TCP" in answer


def test_rust_update_answer_uses_game_panel_customer_language():
    answer = lookup_game_answer("How do I update my Rust server?")
    assert answer is not None
    assert "SteamCMD (App ID `258550`)" in answer
    assert "Cymru Hosting Game Panel" in answer
    assert "Egg" not in answer
    assert "Nest" not in answer
    assert "Pterodactyl" not in answer
    assert "Back up" in answer
    assert "umod.org/games/rust/guide" in answer


def test_rust_umod_plugin_answer_has_install_check_and_path():
    answer = lookup_game_answer("My Rust plugins are not loading")
    assert answer is not None
    assert "`oxide.version`" in answer
    assert "`oxide/plugins`" in answer
    assert "umod.org/documentation/plugins/installation" in answer


def test_rust_console_find_help_is_sourced_and_welsh():
    answer = lookup_game_answer("How do I search for Rust console commands?", language="cy")
    assert answer is not None
    assert "`find <term>`" in answer
    assert "Ffynhonnell: https://wiki.facepunch.com/rust/useful_commands" in answer


def test_unmatched_rust_question_falls_through_without_guessing():
    assert lookup_game_answer("Why is my Rust server crashing after an unknown plugin error?") is None


def test_rust_startup_failure_requests_relevant_evidence_without_destructive_advice():
    answer = lookup_game_answer("My Rust server won't start")
    assert answer is not None
    assert "`Server startup complete`" in answer
    assert "20–30 lines" in answer
    assert "oxide/logs" in answer
    assert "Don't wipe" in answer
    assert "Don't delete `.sav`, `.map`" in answer
    assert "wiki.facepunch.com/rust/FAQ_and_Troubleshooting" in answer


def test_rust_startup_failure_supports_welsh():
    answer = lookup_game_answer("Nid yw fy ngweinydd Rust yn cychwyn", language="cy")
    assert answer is not None
    assert "`Server startup complete`" in answer
    assert "Peidiwch â dileu" in answer
    assert "Ffynonellau:" in answer


def test_rust_plugin_failure_requests_logs_and_checks_oxide():
    answer = lookup_game_answer("My Rust plugin won't load")
    assert answer is not None
    assert "`oxide.version`" in answer
    assert "`oxide/plugins`" in answer
    assert "`oxide/logs`" in answer
    assert "compiler warning" in answer
    assert "up to three TXT/LOG files" in answer
    assert "Redact passwords, API keys and tokens" in answer


def test_rust_plugin_failure_supports_welsh():
    answer = lookup_game_answer("Ategyn Rust ddim yn llwytho", language="cy")
    assert answer is not None
    assert "`oxide.version`" in answer
    assert "`oxide/logs`" in answer
    assert "Ffynonellau:" in answer


def test_unmatched_rust_plugin_or_startup_symptom_still_falls_through():
    assert lookup_game_answer("Why does my Rust server crash only after three hours?") is None


def test_rust_custom_map_freeze_explains_known_cause_without_claiming_certainty():
    answer = lookup_game_answer("My Rust server freezes while loading map")
    assert answer is not None
    assert "custom map" in answer
    assert "ocean area" in answer
    assert "does not prove this is the cause" in answer
    assert "Don't delete the map" in answer


def test_rust_null_reference_startup_error_requests_full_log():
    answer = lookup_game_answer("Rust server NullReferenceException on startup")
    assert answer is not None
    assert "broken prefab" in answer
    assert "full server log" in answer
    assert "Don't delete map or save files" in answer


def test_rust_custom_map_download_error_checks_direct_url():
    answer = lookup_game_answer("Rust couldn't download map")
    assert answer is not None
    assert "direct-download link" in answer
    assert "private tokens removed" in answer
    assert "Don't reset the world" in answer


def test_rust_customer_faqs_do_not_expose_internal_panel_terms():
    answers = [
        lookup_game_answer("Where is the Rust server.cfg file?"),
        lookup_game_answer("My Rust server won't start"),
        lookup_game_answer("Nid yw fy ngweinydd Rust yn cychwyn", language="cy"),
    ]
    for answer in answers:
        assert answer is not None
        assert "Pterodactyl" not in answer
        assert "Egg" not in answer
        assert "Nest" not in answer
