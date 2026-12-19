"""Regression tests for the private Discord server manager."""

import ast
from pathlib import Path

from orinoco.discord.server_manager import (
    _find_authorised_server,
    _format_fresh_resource_summary,
    _format_simple_status_answer,
    is_simple_status_request,
)

SOURCE_PATH = Path("orinoco/discord/server_manager.py")


def _source():
    return SOURCE_PATH.read_text(encoding="utf-8")


def test_server_manager_registers_a_dm_only_private_command():
    source = _source()
    tree = ast.parse(source)
    command = next(
        node for node in ast.walk(tree)
        if isinstance(node, ast.AsyncFunctionDef) and node.name == "server"
    )
    decorators = [ast.unparse(item) for item in command.decorator_list]
    assert "app_commands.dm_only()" in decorators
    assert any("name='server'" in item or 'name="server"' in item for item in decorators)
    assert "ephemeral=True" in ast.get_source_segment(source, command)
    assert "discord_integration_enabled()" in ast.get_source_segment(source, command)
    assert 'get_runtime_setting("modules.hosting_support")' in ast.get_source_segment(source, command)


def test_server_selection_uses_authenticated_inventory_and_live_resources():
    source = _source()
    assert "list_accessible_servers(origin, token)" in source
    assert "get_server_resources(" in source
    assert "configured_panel_origin()" in source
    assert "decrypt_client_token(" in source
    assert "self.values[0]" in source
    assert "next(" in source
    assert "identifier" in source
    assert "interaction_check" in source
    assert "timeout=180" in source


def test_ask_orinoco_revalidates_link_and_never_executes_mutations():
    source = _source()
    assert "revalidate_support_access(" in source
    assert "SupportAccessDenied" in source
    assert "allow_auto_save_memories=False" in source
    assert "persist_exchange=False" in source
    assert "No server changes were made." in source
    assert "Never claim a change" in source
    assert "Do not claim direct console, file, plugin, backup or game-setting access." in source
    assert "send_server_power_signal" not in source
    assert "subprocess" not in source
    assert "console" in source

def test_selected_customer_identity_is_kept_as_integer_for_chat_service():
    source = _source()
    assert "linked_user_id: int" in source
    assert "user_id=self.linked_user_id" in source
    assert "linked_user_id=current_user" in source



def test_selected_server_menu_exposes_confirmation_gated_power_controls():
    source = _source()
    assert "ServerControlsView(" in source
    assert '@discord.ui.button(label="Start"' in source
    assert '@discord.ui.button(label="Restart"' in source
    assert '@discord.ui.button(label="Stop"' in source
    assert "create_power_action_request(" in source
    assert "approve_and_execute_power_action(" in source
    assert "reject_power_action_request" in source
    assert 'message=f"{signal} {self.server_identifier}"' in source
    assert "timeout=300" in source
    assert "Only the customer who requested this action can confirm it." in source


def test_ask_orinoco_explains_real_pterodactyl_capabilities_without_overclaiming():
    source = _source()
    assert "The selected server is linked to this customer's Cymru Hosting Game Panel account" in source
    assert "offers dedicated Start, Stop and Restart controls" in source
    assert "This chat modal cannot execute" in source
    assert "Do not claim direct console, file, plugin, backup or game-setting access." in source


def test_server_manager_support_is_workload_neutral_and_uses_verified_snapshot():
    source = _source()
    assert "The Game Panel can host many kinds of workloads" in source
    assert "Do not assume this is a game server or Minecraft." in source
    assert "workload type" in source.casefold()
    assert "status_summary=status_summary" in source
    assert "Panel snapshot when they opened this" in source
    assert "snapshot may now be stale" in source
    assert "Use Start, Restart or Stop to manage this service" in source


def test_discord_support_uses_only_verified_workload_assessment():
    source = _source()
    assert "service_factory=build_pterodactyl_game_server_status_service" in source
    assert "assessment = await assess_support_workload(" in source
    assert "authenticated_user_id=self.linked_user_id" in source
    assert "server_id=self.server_identifier" in source
    assert 'server_egg.get("name", "").casefold()' in source
    assert "candidate_game_from_egg_name(egg_name)" in source
    assert '"rust" if "rust" in egg_name else None' in source
    assert "game=workload_game" in source
    assert "assessment.status == \"identified\"" in source
    assert "No authoritative game or software version has been verified." in source
    assert "assessment.reported_game_version" in source
    assert "must never be treated as the installed version or an update target" in source
    assert "did not provide sufficient" in source
    assert "Workload assessment: unknown." in source
    assert "bounded read-only classification only" in source
    assert "Treat server-reported protocol or startup-log versions only as unverified hints" in source
    assert "never call the server outdated from these hints alone" in source
    assert "type(exc).__name__" in source
    assert "exc_info=True" not in source


def test_ask_orinoco_uses_verified_bedrock_release_for_bedrock_workloads():
    source = _source()
    assert 'verified_bedrock_workload = (' in source
    assert 'assessment.workload == "minecraft_bedrock"' in source
    assert "refresh_bedrock_release_intelligence," in source
    assert "format_bedrock_release_summary," in source
    assert "build_verified_release_reference(" in source
    assert "is_request=is_bedrock_release_request" in source
    assert "Keep client and dedicated-server package versions separate." in source
    assert "Never infer a server package version from the client version." in source
    assert "java_release_reference or bedrock_release_reference" in source


def test_release_lookup_failure_logging_is_game_neutral():
    source = _source()
    assert '"Discord game release lookup was unavailable (%s)"' in source
    assert '"discord.game_release_lookup_failed"' in source
    assert '"Discord Minecraft release lookup was unavailable (%s)"' not in source
    assert "verified_rust_workload" in source



def test_ask_orinoco_refreshes_authorised_live_resources_before_answering():
    source = _source()
    modal_source = source[source.index("class ServerHelpModal"):]
    preflight = modal_source.index("revalidate_support_access(")
    refresh = modal_source.index("refresh_support_status(")
    assert preflight < refresh
    assert "server_identifier=self.server_identifier" in modal_source
    assert "SupportAccessDenied" in modal_source
    assert "fresh_status = refresh.status" in modal_source
    assert "fresh_status_summary = refresh.summary" in modal_source
    assert "if refresh.error_type:" in modal_source
    assert "This is a freshly retrieved, read-only Cymru Hosting Game Panel " in modal_source
    assert "create_power_action_request(" not in modal_source
    assert "approve_and_execute_power_action(" not in modal_source

def test_ask_orinoco_classifies_research_from_customer_question_not_enriched_prompt():
    source = _source()
    assert "if is_current_information_request(customer_question):" in source
    assert "current_info_request = is_current_information_request(customer_question)" in source
    assert "is_current_information_request(prompt)" not in source
    assert "This snapshot may now be stale; do not present it as " in source
    assert '"current without refreshing it.' in source
    assert "web_search=current_info_request and not (" in source


def test_fresh_resource_summary_handles_missing_and_malformed_payloads():
    assert _format_fresh_resource_summary(None) == "Status: unknown"
    assert _format_fresh_resource_summary({"current_state": "running", "resources": None}) == (
        "Status: Running"
    )
    assert _format_fresh_resource_summary({
        "current_state": "running",
        "resources": [],
    }) == "Status: Running"


def test_fresh_resource_summary_ignores_invalid_numeric_fields():
    summary = _format_fresh_resource_summary({
        "current_state": "running",
        "resources": {
            "cpu_absolute": float("nan"),
            "memory_bytes": float("inf"),
        },
    })
    assert summary == "Status: Running"


def test_fresh_resource_summary_uses_only_allowlisted_panel_state_labels():
    assert _format_fresh_resource_summary({"current_state": "running"}) == "Status: Running"
    assert _format_fresh_resource_summary({"current_state": "install-failed"}) == (
        "Status: Installation failed"
    )
    assert _format_fresh_resource_summary({"current_state": "@everyone **spoofed**"}) == (
        "Status: Unknown"
    )


def test_simple_status_answer_does_not_echo_untrusted_panel_state_text():
    answer = _format_simple_status_answer({
        "current_state": "@everyone **spoofed**",
        "resources": {},
    })
    assert "Fresh Game Panel status" not in answer
    assert "@everyone" not in answer
    assert "reliable current state" in answer


def test_fresh_resource_summary_formats_valid_live_metrics():
    summary = _format_fresh_resource_summary({
        "current_state": "running",
        "resources": {
            "cpu_absolute": 42.25,
            "memory_bytes": 1024 * 1024 * 512,
        },
    })
    assert summary == "Status: Running; CPU: 42.2%; Memory: 512 MiB"


def test_server_authorisation_requires_exact_identifier_in_listed_inventory():
    inventory = [
        {"identifier": "alpha", "name": "Alpha"},
        {"identifier": "beta", "name": "Beta"},
    ]
    assert _find_authorised_server(inventory, "beta") == inventory[1]
    assert _find_authorised_server(inventory, "gamma") is None
    assert _find_authorised_server(inventory, "Beta") is None


def test_server_authorisation_rejects_malformed_inventory_and_entries():
    assert _find_authorised_server(None, "alpha") is None
    assert _find_authorised_server({"identifier": "alpha"}, "alpha") is None
    assert _find_authorised_server(
        [None, "alpha", {"identifier": 123}, {"name": "missing identifier"}],
        "alpha",
    ) is None


def test_fresh_resource_summary_ignores_boolean_negative_and_string_metrics():
    summary = _format_fresh_resource_summary({
        "current_state": "running",
        "resources": {
            "cpu_absolute": True,
            "memory_bytes": -1,
            "disk_bytes": "1024",
        },
    })
    assert summary == "Status: Running"


def test_ask_orinoco_logs_safe_failure_stage_and_correlation_id():
    source = _source()
    assert "correlation_id = uuid.uuid4().hex[:12]" in source
    assert '"event_code": "discord.server_support_failed"' in source
    assert '"correlation_id": correlation_id' in source
    for stage in (
        "account_revalidation",
        "live_resource_refresh",
        "server_setup_lookup",
        "workload_assessment",
        "hosting_reference_build",
        "knowledge_reference_build",
        "release_intelligence_lookup",
        "server_access_revalidation",
        "model_generation",
        "discord_delivery",
        "support_upload_registration",
    ):
        assert f'stage = "{stage}"' in source

def test_ask_orinoco_never_sends_a_second_failure_after_answer_delivery_attempt():
    source = _source()
    assert "response_delivery_attempted = False" in source
    assert "response_delivery_attempted = True" in source
    assert "if not response_delivery_attempted:" in source
    assert "potentially contradictory response" in source


def test_ask_orinoco_catches_account_revalidation_failures():
    source = _source()
    modal = source[source.index("class ServerHelpModal"):]
    preflight = modal[modal.index("stage = \"account_revalidation\""):modal.index("prompt = (")]
    assert "revalidate_support_access(" in preflight
    assert "except SupportAccessDenied as exc:" in preflight
    assert "discord.server_support_failed" in preflight
    assert "Please reopen /server and try again." in preflight

def test_ask_orinoco_keeps_attachment_registration_failure_non_blocking():
    source = _source()
    modal = source[source.index("class ServerHelpModal"):]
    registration = modal[modal.index('stage = "support_upload_registration"'):modal.index('stage = "discord_delivery"')]
    assert "try:" in registration
    assert "except Exception as upload_exc:" in registration
    assert "discord.server_support_upload_registration_failed" in registration
    assert "upload_guidance =" in registration
    assert "send it in this DM within 10 minutes" in registration


def test_ask_orinoco_support_response_uses_real_line_breaks():
    source = _source()
    assert r'"\n\nIf you have a small text log' in source
    assert r'answer + upload_guidance + "\n\nNo server changes were made."' in source


def test_simple_status_questions_are_answered_from_fresh_panel_snapshot():
    for question in (
        "tell me the server status",
        "is it running?",
        "is the server online?",
        "is the server offline?",
        "Beth yw statws y gweinydd?",
        "Ydy'r gweinydd yn rhedeg?",
        "Ydy'r gweinydd ar-lein?",
    ):
        assert is_simple_status_request(question), question

    for question in (
        "what is the latest Minecraft version?",
        "how do I install a plugin?",
        "please restart my server",
        "how do I get my server running?",
        "why is my server offline?",
        "help, my server is not running",
        "what can I do if my server is offline?",
        "hello there",
    ):
        assert not is_simple_status_request(question), question


def test_ask_orinoco_short_circuits_simple_status_before_model_generation():
    source = _source()
    modal = source[source.index("class ServerHelpModal"):]
    refresh = modal.index("refresh_support_status(")
    short_circuit = modal.index("if is_simple_status_request(customer_question):")
    model = modal.index("turn = await generate_support_answer(")
    assert refresh < short_circuit < model
    direct = modal[short_circuit:model]
    assert "fresh_status_summary" in direct
    assert "_format_simple_status_answer(fresh_status)" in direct
    assert "response_delivery_attempted = True" in direct
    assert "await deliver_support_answer(" in direct
    assert "return" in direct


def test_simple_status_answer_uses_only_fresh_panel_state():
    answer = _format_simple_status_answer({
        "current_state": "running",
        "resources": {"cpu_absolute": 12.5, "memory_bytes": 1024 * 1024 * 256},
    })
    assert answer == "Fresh Game Panel status:\nStatus: Running; CPU: 12.5%; Memory: 256 MiB"


def test_simple_status_answer_does_not_present_missing_or_malformed_state_as_current():
    unavailable = _format_simple_status_answer(None)
    assert "couldn't retrieve a fresh live status" in unavailable
    assert "may be stale" in unavailable

    malformed = _format_simple_status_answer({"current_state": None, "resources": {}})
    assert "did not provide a reliable current state" in malformed
    assert "Fresh Game Panel status" not in malformed


def test_simple_status_answer_ignores_invalid_resource_metrics():
    answer = _format_simple_status_answer({
        "current_state": "running",
        "resources": {"cpu_absolute": float("nan"), "memory_bytes": -1},
    })
    assert answer == "Fresh Game Panel status:\nStatus: Running"


def test_ask_orinoco_revalidates_access_after_release_research_and_before_model_use():
    source = _source()
    modal = source[source.index("class ServerHelpModal"):]
    release_lookup = modal.index('stage = "release_intelligence_lookup"')
    final_preflight = modal.rindex('stage = "server_access_revalidation"')
    model_generation = modal.index("turn = await generate_support_answer(")
    assert release_lookup < final_preflight < model_generation
    guarded = modal[final_preflight:model_generation]
    assert "await revalidate_support_access(" in guarded
    assert "same_support_access(support_access, final_support_access)" in guarded
    assert "expected_linked_user_id=self.linked_user_id" in guarded
    assert "server_identifier=self.server_identifier" in guarded
    assert "except SupportAccessDenied as access_exc:" in guarded
    assert "except Exception as access_exc:" in guarded
    assert "Please reopen /server and try again." in guarded



def test_ask_orinoco_shows_safe_reference_for_support_failures():
    source = _source()
    assert "Reference: {correlation_id}." in source
    assert "correlation_id = uuid.uuid4().hex[:12]" in source
