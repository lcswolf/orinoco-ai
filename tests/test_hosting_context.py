"""Tests for account-scoped Pterodactyl context supplied to chat."""

import asyncio
import pathlib

from cryptography.fernet import Fernet

from orinoco.db import (
    create_user,
    delete_hosting_client_credential,
    initialise_database,
    save_hosting_client_credential,
)
from orinoco.hosting.credentials import encrypt_client_token
from orinoco.hosting import context as hosting_context
from orinoco.runtime_settings import load_runtime_settings, reset_runtime_settings


def _connected_customer(tmp_path, monkeypatch, username):
    database = tmp_path / "hosting-context.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    monkeypatch.setenv("ENABLE_HOSTING_SUPPORT", "true")
    monkeypatch.setenv("ORINOCO_PTERODACTYL_URL", "https://panel.example.test")
    monkeypatch.setenv(
        "ORINOCO_HOSTING_ENCRYPTION_KEY", Fernet.generate_key().decode()
    )
    initialise_database(database)
    user = create_user(
        username, "a-long-test-password-123", database_path=database
    )
    encrypted = encrypt_client_token("ptlc_test_customer_key")
    save_hosting_client_credential(
        user.id,
        "https://panel.example.test",
        encrypted,
        database_path=database,
    )
    return database, user


def test_unrelated_chat_does_not_query_pterodactyl(tmp_path, monkeypatch):
    database = tmp_path / "unrelated.sqlite3"
    monkeypatch.setenv("ENABLE_HOSTING_SUPPORT", "true")
    reset_runtime_settings()

    async def unexpected(*_args, **_kwargs):
        raise AssertionError("Panel should not be queried for unrelated chat")

    monkeypatch.setattr(hosting_context, "list_accessible_servers", unexpected)
    result = asyncio.run(
        hosting_context.build_hosting_reference_section(
            user_id=1,
            message="Can you explain photosynthesis?",
            database_path=database,
        )
    )
    assert result is None

    generic_server_question = asyncio.run(
        hosting_context.build_hosting_reference_section(
            user_id=1,
            message="What is a server?",
            database_path=database,
        )
    )
    assert generic_server_question is None

    generic_panel_question = asyncio.run(
        hosting_context.build_hosting_reference_section(
            user_id=1,
            message="What is a control panel?",
            database_path=database,
        )
    )
    assert generic_panel_question is None


def test_natural_status_phrases_are_recognised_as_customer_server_intent():
    for phrase in (
        "Is my server up?",
        "Is my Minecraft server working?",
        "Is my game server alive?",
        "Can you see if my server is reachable?",
        "Has my server gone down?",
    ):
        assert hosting_context.requires_linked_hosting_account(phrase), phrase


def test_hosting_question_without_link_explains_connection_needed(
    tmp_path, monkeypatch
):
    database = tmp_path / "unlinked.sqlite3"
    monkeypatch.setenv("ORINOCO_DATABASE_PATH", str(database))
    monkeypatch.setenv("ENABLE_HOSTING_SUPPORT", "true")
    initialise_database(database)
    reset_runtime_settings()
    load_runtime_settings(database_path=database)
    user = create_user(
        "unlinkedpanel", "a-long-test-password-123", database_path=database
    )

    result = asyncio.run(
        hosting_context.build_hosting_reference_section(
            user_id=user.id,
            message="Is my Minecraft server online?",
            database_path=database,
        )
    )
    assert result is not None
    assert "no linked Cymru Hosting Game Panel" in result
    assert "No Panel data was queried" in result


def test_server_inventory_is_limited_to_linked_customer(
    tmp_path, monkeypatch
):
    database, user = _connected_customer(
        tmp_path, monkeypatch, "inventorycustomer"
    )
    calls = []

    async def list_servers(origin, token):
        calls.append((origin, token))
        return [
            {
                "identifier": "mine123",
                "name": "Customer Minecraft",
                "node": "node-a",
                "limits": {"memory": 4096},
            }
        ]

    monkeypatch.setattr(
        hosting_context, "configured_panel_origin",
        lambda: "https://panel.example.test",
    )
    monkeypatch.setattr(
        hosting_context, "list_accessible_servers", list_servers
    )

    result = asyncio.run(
        hosting_context.build_hosting_reference_section(
            user_id=user.id,
            message="Which servers are mine?",
            database_path=database,
        )
    )

    assert calls == [
        ("https://panel.example.test", "ptlc_test_customer_key")
    ]
    assert "Customer Minecraft" in result
    assert "mine123" in result
    assert '"memory": 4096' in result


def test_resource_question_resolves_server_only_from_customer_list(
    tmp_path, monkeypatch
):
    database, user = _connected_customer(
        tmp_path, monkeypatch, "resourcecustomer"
    )
    calls = []

    async def list_servers(_origin, token):
        assert token == "ptlc_test_customer_key"
        return [
            {"identifier": "mine123", "name": "My Minecraft", "limits": {}}
        ]

    async def get_resources(_origin, token, identifier):
        calls.append((token, identifier))
        return {
            "current_state": "running",
            "resources": {"cpu_absolute": 18.5, "memory_bytes": 1024},
        }

    monkeypatch.setattr(
        hosting_context, "configured_panel_origin",
        lambda: "https://panel.example.test",
    )
    monkeypatch.setattr(
        hosting_context, "list_accessible_servers", list_servers
    )
    monkeypatch.setattr(
        hosting_context, "get_server_resources", get_resources
    )

    class FakeStatusService:
        async def check(self, *, authenticated_user_id, server_id, game="minecraft_java"):
            from orinoco.investigation.contracts import CheckResult
            return CheckResult(status="healthy", details={"players_online": 2, "players_max": 10})

    monkeypatch.setattr(
        "orinoco.hosting.minecraft_status.build_pterodactyl_minecraft_status_service",
        lambda *, database_path: FakeStatusService(),
    )

    result = asyncio.run(
        hosting_context.build_hosting_reference_section(
            user_id=user.id,
            message="Is My Minecraft online and how much CPU is it using?",
            database_path=database,
        )
    )

    assert calls == [("ptlc_test_customer_key", "mine123")]
    assert '"current_state": "running"' in result
    assert '"cpu_absolute": 18.5' in result
    assert "untrusted provider data" in result


def test_ambiguous_resource_question_does_not_guess_server(
    tmp_path, monkeypatch
):
    database, user = _connected_customer(
        tmp_path, monkeypatch, "ambiguouscustomer"
    )
    telemetry_calls = []

    async def list_servers(_origin, _token):
        return [
            {"identifier": "alpha1", "name": "Alpha", "limits": {}},
            {"identifier": "beta22", "name": "Beta", "limits": {}},
        ]

    async def get_resources(*args):
        telemetry_calls.append(args)
        raise AssertionError("Ambiguous server must not be queried")

    monkeypatch.setattr(
        hosting_context, "configured_panel_origin",
        lambda: "https://panel.example.test",
    )
    monkeypatch.setattr(
        hosting_context, "list_accessible_servers", list_servers
    )
    monkeypatch.setattr(
        hosting_context, "get_server_resources", get_resources
    )

    result = asyncio.run(
        hosting_context.build_hosting_reference_section(
            user_id=user.id,
            message="Are my servers online?",
            database_path=database,
        )
    )

    assert "ambiguous" in result
    assert "Alpha" in result and "Beta" in result
    assert telemetry_calls == []


def test_two_customers_resolve_different_panel_credentials(
    tmp_path, monkeypatch
):
    database, first = _connected_customer(
        tmp_path, monkeypatch, "firstpanelcustomer"
    )
    second = create_user(
        "secondpanelcustomer",
        "another-long-password-456",
        database_path=database,
    )
    second_key = encrypt_client_token("ptlc_second_customer_key")
    save_hosting_client_credential(
        second.id,
        "https://panel.example.test",
        second_key,
        database_path=database,
    )
    observed_tokens = []

    async def list_servers(_origin, token):
        observed_tokens.append(token)
        return [{
            "identifier": "server" + str(len(observed_tokens)),
            "name": "Customer " + str(len(observed_tokens)),
            "limits": {},
        }]

    monkeypatch.setattr(
        hosting_context, "configured_panel_origin",
        lambda: "https://panel.example.test",
    )
    monkeypatch.setattr(
        hosting_context, "list_accessible_servers", list_servers
    )

    first_result = asyncio.run(
        hosting_context.build_hosting_reference_section(
            user_id=first.id,
            message="Which servers are mine?",
            database_path=database,
        )
    )
    second_result = asyncio.run(
        hosting_context.build_hosting_reference_section(
            user_id=second.id,
            message="Which servers are mine?",
            database_path=database,
        )
    )

    assert observed_tokens == [
        "ptlc_test_customer_key", "ptlc_second_customer_key"
    ]
    assert "Customer 1" in first_result and "Customer 2" not in first_result
    assert "Customer 2" in second_result and "Customer 1" not in second_result


def test_welsh_server_status_question_uses_customer_panel_context(
    tmp_path, monkeypatch
):
    database, user = _connected_customer(
        tmp_path, monkeypatch, "welshpanelcustomer"
    )

    async def list_servers(_origin, _token):
        return [{"identifier": "cymraeg1", "name": "Minecraft Cymraeg", "limits": {}}]

    async def get_resources(_origin, _token, identifier):
        assert identifier == "cymraeg1"
        return {"current_state": "running", "resources": {"memory_bytes": 2048}}

    monkeypatch.setattr(
        hosting_context, "configured_panel_origin",
        lambda: "https://panel.example.test",
    )
    monkeypatch.setattr(
        hosting_context, "list_accessible_servers", list_servers
    )
    monkeypatch.setattr(
        hosting_context, "get_server_resources", get_resources
    )

    result = asyncio.run(
        hosting_context.build_hosting_reference_section(
            user_id=user.id,
            message="Ydy fy ngweinydd ar-lein?",
            database_path=database,
        )
    )

    assert result is not None
    assert '"current_state": "running"' in result
    assert "Minecraft Cymraeg" in result


def test_disconnect_during_panel_lookup_prevents_context_use(
    tmp_path, monkeypatch
):
    database, user = _connected_customer(
        tmp_path, monkeypatch, "disconnectpanel"
    )
    telemetry_calls = []

    async def list_servers(_origin, _token):
        delete_hosting_client_credential(user.id, database_path=database)
        return [{"identifier": "mine123", "name": "My Server", "limits": {}}]

    async def get_resources(*args):
        telemetry_calls.append(args)
        raise AssertionError("Revoked credential must not be used")

    monkeypatch.setattr(
        hosting_context, "configured_panel_origin",
        lambda: "https://panel.example.test",
    )
    monkeypatch.setattr(
        hosting_context, "list_accessible_servers", list_servers
    )
    monkeypatch.setattr(
        hosting_context, "get_server_resources", get_resources
    )

    result = asyncio.run(
        hosting_context.build_hosting_reference_section(
            user_id=user.id,
            message="Is my server online?",
            database_path=database,
        )
    )

    assert "connection changed while the request was running" in result
    assert telemetry_calls == []


def test_discord_hosting_answers_are_delivered_by_dm_only():
    from pathlib import Path

    source = Path("orinoco/discord/worker.py").read_text(encoding="utf-8")
    private_method = source.split(
        "async def _send_private_hosting_reply", 1
    )[1].split("async def _process_message", 1)[0]
    assert "await message.author.send(" in private_method
    assert "I won't post " in private_method
    assert "account details in this channel." in private_method
    assert "allowed_mentions=discord.AllowedMentions.none()" in private_method
    assert "if private_hosting_request or hosting_reference is not None:" in source
    assert "await self._send_private_hosting_reply(message, turn.answer)" in source


def test_personal_hosting_requests_are_private_even_without_panel_data():
    source = pathlib.Path("orinoco/discord/worker.py").read_text(encoding="utf-8")
    process_start = source.index("    async def _process_message")
    process_end = source.index("async def run()", process_start)
    process_source = source[process_start:process_end]

    assert "requires_linked_hosting_account(content)" in process_source
    assert "and not _is_manual_public_minecraft_request(content)" in process_source
    assert "private_hosting_request = (" in source
    assert "and not _is_manual_public_minecraft_request(content)" in source
    assert "request_content = re.sub" in source
    assert "requires_linked_hosting_account(request_content)" in source
    assert "and not _is_manual_public_minecraft_request(request_content)" in source
    assert "if private_hosting_request or hosting_reference is not None:" in source
    assert "and not private_hosting_request" in source
    assert "Keep live status and customer-specific references out of reusable chat history." in source
    mapping_start = process_source.index("        if (\n            conversation_id is None")
    mapping_end = process_source.index("        # Recheck link and channel policy before emitting a reply", mapping_start)
    assert "and not private_hosting_request" in process_source[mapping_start:mapping_end]


def test_discord_panel_turns_do_not_reuse_or_replace_shared_channel_history():
    from pathlib import Path

    source = Path("orinoco/discord/worker.py").read_text(encoding="utf-8")
    assert "conversation_id = None" in source
    process_start = source.index("    async def _process_message")
    process_end = source.index("async def run()", process_start)
    process_source = source[process_start:process_end]
    assert "and not private_hosting_request" in process_source
    assert "set_discord_guest_conversation_id" in process_source


def test_bare_game_or_pterodactyl_mention_does_not_fetch_customer_inventory(
    tmp_path, monkeypatch
):
    database = tmp_path / "bare-provider-mention.sqlite3"
    monkeypatch.setenv("ENABLE_HOSTING_SUPPORT", "true")

    async def unexpected(*_args, **_kwargs):
        raise AssertionError("A bare provider mention must not query the Panel")

    monkeypatch.setattr(hosting_context, "list_accessible_servers", unexpected)
    for question in ("Tell me about Minecraft.", "What is Pterodactyl?"):
        result = asyncio.run(
            hosting_context.build_hosting_reference_section(
                user_id=1,
                message=question,
                database_path=database,
            )
        )
        assert result is None


def test_server_selection_requires_complete_name_or_identifier():
    servers = [
        {"name": "Mine", "identifier": "mine123", "limits": {}},
        {"name": "My Minecraft", "identifier": "minecraft2", "limits": {}},
    ]
    assert hosting_context._select_server(
        "Is My Minecraft online?", servers
    ) == servers[1]
    assert hosting_context._select_server(
        "Is my server online?", servers
    ) is None

def test_disconnect_during_resource_fetch_discards_telemetry(
    tmp_path, monkeypatch
):
    database, user = _connected_customer(
        tmp_path, monkeypatch, "disconnectduringresources"
    )

    async def list_servers(_origin, _token):
        return [{"identifier": "mine123", "name": "My Server", "limits": {}}]

    async def get_resources(_origin, _token, _identifier):
        delete_hosting_client_credential(user.id, database_path=database)
        return {
            "current_state": "running",
            "resources": {"cpu_absolute": 12.5},
        }

    monkeypatch.setattr(
        hosting_context, "configured_panel_origin",
        lambda: "https://panel.example.test",
    )
    monkeypatch.setattr(
        hosting_context, "list_accessible_servers", list_servers
    )
    monkeypatch.setattr(
        hosting_context, "get_server_resources", get_resources
    )

    result = asyncio.run(
        hosting_context.build_hosting_reference_section(
            user_id=user.id,
            message="Is my server online?",
            database_path=database,
        )
    )

    assert "connection changed while the resource request was running" in result
    assert "current_state" not in result
    assert "cpu_absolute" not in result



def test_minecraft_status_chat_uses_authenticated_pterodactyl_server_reference(
    tmp_path, monkeypatch
):
    database, user = _connected_customer(
        tmp_path, monkeypatch, "minecraftstatuscustomer"
    )
    calls = []

    async def list_servers(_origin, _token):
        return [{"identifier": "mine123", "name": "My Minecraft", "limits": {}}]

    class FakeService:
        async def check(self, *, authenticated_user_id, server_id, game="minecraft_java"):
            calls.append((authenticated_user_id, server_id, game))
            from orinoco.investigation.contracts import CheckResult
            return CheckResult(
                status="healthy",
                details={"players_online": 3, "players_max": 20},
            )

    monkeypatch.setattr(
        hosting_context, "configured_panel_origin",
        lambda: "https://panel.example.test",
    )
    monkeypatch.setattr(
        hosting_context, "list_accessible_servers", list_servers
    )
    monkeypatch.setattr(
        "orinoco.hosting.minecraft_status.build_pterodactyl_minecraft_status_service",
        lambda *, database_path: FakeService(),
    )
    async def unexpected_resources(*_args):
        raise AssertionError("A healthy quick ping should not trigger deeper telemetry")
    monkeypatch.setattr(hosting_context, "get_server_resources", unexpected_resources)

    result = asyncio.run(
        hosting_context.build_hosting_reference_section(
            user_id=user.id,
            message="Is My Minecraft online?",
            database_path=database,
        )
    )

    assert calls == [(user.id, "mine123", "minecraft_java")]
    assert "Verified Minecraft Java Server List Ping response" in result
    assert "players 3 of 20" in result


def test_bedrock_status_chat_uses_authenticated_bedrock_server_reference(
    tmp_path, monkeypatch
):
    database, user = _connected_customer(
        tmp_path, monkeypatch, "bedrockstatuscustomer"
    )
    calls = []

    async def list_servers(_origin, _token):
        return [{"identifier": "bedrock1", "name": "My Bedrock Server", "limits": {}}]

    class FakeService:
        async def check(self, *, authenticated_user_id, server_id, game="minecraft_java"):
            calls.append((authenticated_user_id, server_id, game))
            from orinoco.investigation.contracts import CheckResult
            return CheckResult(
                status="healthy",
                details={"players_online": 5, "players_max": 20},
            )

    monkeypatch.setattr(
        hosting_context, "configured_panel_origin",
        lambda: "https://panel.example.test",
    )
    monkeypatch.setattr(hosting_context, "list_accessible_servers", list_servers)
    monkeypatch.setattr(
        "orinoco.hosting.minecraft_status.build_pterodactyl_minecraft_status_service",
        lambda *, database_path: FakeService(),
    )

    async def unexpected_resources(*_args):
        raise AssertionError("A healthy Bedrock ping should not trigger deeper telemetry")

    monkeypatch.setattr(hosting_context, "get_server_resources", unexpected_resources)
    result = asyncio.run(
        hosting_context.build_hosting_reference_section(
            user_id=user.id,
            message="Is my Minecraft Bedrock server online?",
            database_path=database,
        )
    )

    assert calls == [(user.id, "bedrock1", "minecraft_bedrock")]
    assert "Verified Minecraft Bedrock RakNet response" in result
    assert "players 5 of 20" in result


def test_inconclusive_minecraft_ping_falls_back_to_panel_telemetry(
    tmp_path, monkeypatch
):
    database, user = _connected_customer(
        tmp_path, monkeypatch, "minecraftfallbackcustomer"
    )

    async def list_servers(_origin, _token):
        return [{"identifier": "mine123", "name": "My Minecraft", "limits": {}}]

    class FakeStatusService:
        async def check(self, *, authenticated_user_id, server_id, game="minecraft_java"):
            from orinoco.investigation.contracts import CheckResult
            return CheckResult(status="timed_out")

    async def get_resources(_origin, _token, _identifier):
        return {"current_state": "running", "resources": {"memory_bytes": 2048}}

    monkeypatch.setattr(
        hosting_context, "configured_panel_origin",
        lambda: "https://panel.example.test",
    )
    monkeypatch.setattr(hosting_context, "list_accessible_servers", list_servers)
    monkeypatch.setattr(hosting_context, "get_server_resources", get_resources)
    monkeypatch.setattr(
        "orinoco.hosting.minecraft_status.build_pterodactyl_minecraft_status_service",
        lambda *, database_path: FakeStatusService(),
    )

    result = asyncio.run(
        hosting_context.build_hosting_reference_section(
            user_id=user.id,
            message="Is My Minecraft online?",
            database_path=database,
        )
    )

    assert "timed out" in result
    assert "does not prove" in result
    assert '"current_state": "running"' in result





def test_explicit_public_minecraft_target_bypasses_hosting_link_gate():
    source = pathlib.Path("orinoco/discord/worker.py").read_text(encoding="utf-8")
    assert "def _is_manual_public_minecraft_request(message: str) -> bool:" in source
    assert "parse_manual_minecraft_target(message) is not None" in source
    assert "and not _is_manual_public_minecraft_request(request_content)" in source
    assert "and not _is_manual_public_minecraft_request(content)" in source


def test_discord_manual_status_uses_isolated_nonpersistent_conversation():
    source = pathlib.Path("orinoco/discord/worker.py").read_text(encoding="utf-8")
    process_start = source.index("    async def _process_message")
    process_end = source.index("async def run()", process_start)
    process_source = source[process_start:process_end]

    isolation_start = process_source.index("        if (\n            private_hosting_request")
    isolation_end = process_source.index("        # Recheck account linking", isolation_start)
    assert "or manual_minecraft_reference is not None" in process_source[isolation_start:isolation_end]

    mapping_start = process_source.index("        if (\n            conversation_id is None")
    mapping_end = process_source.index("        # Recheck link and channel policy before emitting a reply", mapping_start)
    assert "and manual_minecraft_reference is None" in process_source[mapping_start:mapping_end]


def test_discord_public_manual_minecraft_status_does_not_require_link_or_private_delivery():
    source = pathlib.Path("orinoco/discord/worker.py").read_text(encoding="utf-8")
    process_start = source.index("    async def _process_message")
    process_end = source.index("async def run()", process_start)
    process_source = source[process_start:process_end]

    assert "manual_minecraft_reference = await build_manual_minecraft_reference(" in process_source
    assert "if linked_user_id is not None else None" not in process_source
    assert "if private_hosting_request or hosting_reference is not None:" in process_source
    assert "if private_hosting_request or hosting_reference is not None or manual_minecraft_reference is not None:" not in process_source


def test_only_personal_hosted_server_requests_require_account_linking():
    requires_link = hosting_context.requires_linked_hosting_account

    assert requires_link("Is my Minecraft server online?")
    assert requires_link("Can you show me my server CPU usage?")
    assert requires_link("Which servers are mine?")
    assert requires_link("What servers do I have?")
    assert requires_link("Can you check the server I host with you?")
    assert requires_link("Can you check my server hosted by you?")
    assert requires_link("Can you restart my Minecraft server?")
    assert requires_link("Restart my server")
    assert requires_link("Can you show me my server console?")
    assert requires_link("Can you show me my server config?")
    assert requires_link("My Minecraft server keeps crashing.")
    assert requires_link("My hosted server is down.")
    assert requires_link("My Minecraft server won't connect.")
    assert requires_link("My server keeps lagging.")
    assert not requires_link("I have a Minecraft server; how do I install plugins?")
    assert not requires_link("How do I check which plugins are compatible with my Minecraft server?")
    assert not requires_link("Can you check whether this Minecraft plugin works with my server?")
    assert not requires_link("How do I configure my Minecraft server?")
    assert not requires_link("How do I find my Minecraft server logs?")
    assert not requires_link("How do I read my Minecraft server console?")
    assert not requires_link("How do I fix a crash on my Minecraft server?")
    assert not requires_link("How do I install a Minecraft server?")
    assert not requires_link("How do I start my Minecraft server?")
    assert not requires_link("How do I stop my Minecraft server from lagging?")
    assert not requires_link("How do I restart my Minecraft server?")
    assert not requires_link("What is a Pterodactyl panel?")
    assert not requires_link("Can you explain server hosting?")
    assert not requires_link("What Minecraft servers are available?")
    assert not requires_link("How do I fix a Minecraft plugin?")
