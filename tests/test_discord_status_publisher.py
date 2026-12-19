"""Tests for the consent-based Discord status message publisher."""
import asyncio
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

from orinoco.discord import status_posts


SUBSCRIPTION = {
    "subscription_id": 7,
    "lease_token": "a" * 32,
    "discord_user_id": "12345678901234567",
    "guild_id": "22345678901234567",
    "channel_id": "32345678901234567",
    "message_id": "42345678901234567",
    "user_id": 9,
    "panel_account_id": "123",
    "server_identifier": "server123",
    "server_name": "My Minecraft Server",
    "failure_count": 0,
    "stable_successes": 0,
}


def _patch_common(monkeypatch):
    edits = []
    completions = []
    monkeypatch.setattr(status_posts, "get_database_path", lambda: Path("/tmp/status-test.sqlite"))
    monkeypatch.setattr(status_posts, "_scheduler_metrics", lambda: {
        "cpu_pressure_ratio": 0.0,
        "memory_pressure_ratio": 0.0,
        "support_queue_depth": 0,
        "support_queue_oldest_seconds": 0,
        "support_processing_seconds": 0,
    })
    async def current(_subscription_id, _token):
        return True
    monkeypatch.setattr(status_posts, "_lease_is_current", current)
    async def member(_client, _guild_id, _discord_user_id):
        return True
    monkeypatch.setattr(status_posts, "_customer_is_guild_member", member)
    monkeypatch.setattr(status_posts, "get_discord_panel_customer_user_id", lambda *_a, **_k: 9)
    monkeypatch.setattr(status_posts, "get_discord_panel_account", lambda *_a, **_k: {
        "panel_account_id": "123",
        "panel_origin": "https://panel.example.test",
        "encrypted_token": "ciphertext",
        "linked_at": "2026-12-01T00:00:00+00:00",
    })
    monkeypatch.setattr(status_posts, "configured_panel_origin", lambda: "https://panel.example.test")
    monkeypatch.setattr(status_posts, "decrypt_client_token", lambda _value: "ptlc_test")
    async def inventory(_origin, _token):
        return [{"identifier": "server123", "name": "My Minecraft Server"}]
    monkeypatch.setattr(status_posts, "list_accessible_servers", inventory)
    async def edit(_client, guild, channel, message, body):
        edits.append((guild, channel, message, body))
    monkeypatch.setattr(status_posts, "_edit_existing_message", edit)
    def complete(**kwargs):
        completions.append(kwargs)
        return True
    monkeypatch.setattr(status_posts, "complete_discord_server_status_check", complete)
    return edits, completions


def test_refresh_edits_only_the_stored_message_and_records_online(monkeypatch):
    edits, completions = _patch_common(monkeypatch)
    provider_updates = []
    monkeypatch.setattr(
        status_posts, "update_hosting_monitoring_provider_state",
        lambda **kwargs: provider_updates.append(kwargs),
    )
    async def resources(_origin, _token, _identifier):
        return {"current_state": "running", "resources": {}}
    monkeypatch.setattr(status_posts, "get_server_resources", resources)

    asyncio.run(status_posts.refresh_status_message(object(), dict(SUBSCRIPTION)))

    assert len(edits) == 1
    assert edits[0][:3] == (
        SUBSCRIPTION["guild_id"], SUBSCRIPTION["channel_id"], SUBSCRIPTION["message_id"]
    )
    assert "**Game Panel process:** Running" in edits[0][3]
    assert len(completions) == 1
    assert completions[0]["state"] == "online"
    assert completions[0]["success"] is True
    assert completions[0]["effective_interval_seconds"] == 300
    assert len(provider_updates) == 1
    assert provider_updates[0]["failed"] is False
    assert provider_updates[0]["latency_ms"] >= 0


def test_provider_failure_is_inconclusive_and_never_reported_as_offline(monkeypatch):
    edits, completions = _patch_common(monkeypatch)
    provider_updates = []
    monkeypatch.setattr(
        status_posts, "update_hosting_monitoring_provider_state",
        lambda **kwargs: provider_updates.append(kwargs),
    )
    async def resources(_origin, _token, _identifier):
        raise RuntimeError("provider unavailable")
    monkeypatch.setattr(status_posts, "get_server_resources", resources)

    asyncio.run(status_posts.refresh_status_message(object(), dict(SUBSCRIPTION)))

    assert "Temporarily unavailable" in edits[0][3]
    assert "not being treated as a stopped result" in edits[0][3]
    assert completions[0]["state"] == "inconclusive"
    assert completions[0]["success"] is False
    assert completions[0]["effective_interval_seconds"] == 600
    assert len(provider_updates) == 1
    assert provider_updates[0]["failed"] is True


def test_account_change_after_inventory_prevents_resource_fetch(monkeypatch):
    _patch_common(monkeypatch)
    calls = 0
    disabled = []

    def changing_account(*_args, **_kwargs):
        nonlocal calls
        calls += 1
        account = {
            "panel_account_id": "123",
            "panel_origin": "https://panel.example.test",
            "encrypted_token": "ciphertext",
            "linked_at": "2026-12-01T00:00:00+00:00",
        }
        if calls > 1:
            account["encrypted_token"] = "new-ciphertext"
        return account

    async def forbidden_resources(*_args, **_kwargs):
        raise AssertionError("resources must not be fetched after the account binding changes")

    async def stop(_client, **kwargs):
        disabled.append(kwargs)

    monkeypatch.setattr(status_posts, "get_discord_panel_account", changing_account)
    monkeypatch.setattr(status_posts, "get_server_resources", forbidden_resources)
    monkeypatch.setattr(status_posts, "_disable_and_notify", stop)

    asyncio.run(status_posts.refresh_status_message(object(), dict(SUBSCRIPTION)))

    assert calls == 2
    assert len(disabled) == 1
    assert "changed during the status check" in disabled[0]["reason"]


def test_account_change_before_publish_prevents_message_edit(monkeypatch):
    edits, _completions = _patch_common(monkeypatch)
    calls = 0
    disabled = []

    def changing_account(*_args, **_kwargs):
        nonlocal calls
        calls += 1
        account = {
            "panel_account_id": "123",
            "panel_origin": "https://panel.example.test",
            "encrypted_token": "ciphertext",
            "linked_at": "2026-12-01T00:00:00+00:00",
        }
        if calls > 2:
            account["linked_at"] = "2026-12-19T12:00:00+00:00"
        return account

    async def resources(_origin, _token, _identifier):
        return {"current_state": "running", "resources": {}}

    async def stop(_client, **kwargs):
        disabled.append(kwargs)

    monkeypatch.setattr(status_posts, "get_discord_panel_account", changing_account)
    monkeypatch.setattr(status_posts, "get_server_resources", resources)
    monkeypatch.setattr(status_posts, "_disable_and_notify", stop)

    asyncio.run(status_posts.refresh_status_message(object(), dict(SUBSCRIPTION)))

    assert calls == 3
    assert edits == []
    assert len(disabled) == 1
    assert "changed before the status update" in disabled[0]["reason"]


def test_stale_lease_does_not_query_panel_or_edit_message(monkeypatch):
    edits = []
    async def stale(_subscription_id, _token):
        return False
    monkeypatch.setattr(status_posts, "_lease_is_current", stale)
    async def forbidden(*_args, **_kwargs):
        raise AssertionError("a stale lease must not access customer data")
    monkeypatch.setattr(status_posts, "get_discord_panel_customer_user_id", forbidden)
    monkeypatch.setattr(status_posts, "_edit_existing_message", forbidden)

    asyncio.run(status_posts.refresh_status_message(object(), dict(SUBSCRIPTION)))

    assert edits == []



def test_customer_leaving_guild_revokes_status_post_before_panel_lookup(monkeypatch):
    disabled = []
    monkeypatch.setattr(status_posts, "get_database_path", lambda: Path("/tmp/status-test.sqlite"))
    async def current(_subscription_id, _token):
        return True
    async def member(_client, _guild_id, _discord_user_id):
        return False
    async def forbidden(*_args, **_kwargs):
        raise AssertionError("Panel data must not be fetched after guild membership is lost")
    async def disable(_client, **kwargs):
        disabled.append(kwargs)
    monkeypatch.setattr(status_posts, "_lease_is_current", current)
    monkeypatch.setattr(status_posts, "_customer_is_guild_member", member)
    monkeypatch.setattr(status_posts, "_disable_and_notify", disable)
    monkeypatch.setattr(status_posts, "get_discord_panel_customer_user_id", forbidden)

    asyncio.run(status_posts.refresh_status_message(object(), dict(SUBSCRIPTION)))

    assert len(disabled) == 1
    assert disabled[0]["subscription_id"] == SUBSCRIPTION["subscription_id"]
    assert "no longer a member" in disabled[0]["reason"]



def test_deleted_status_message_disables_subscription_and_notifies(monkeypatch):
    edits, completions = _patch_common(monkeypatch)
    disabled = []

    class FakeNotFound(Exception):
        pass

    async def resources(_origin, _token, _identifier):
        return {"current_state": "running", "resources": {}}

    async def missing_message(*_args, **_kwargs):
        raise FakeNotFound("message deleted")

    async def stop(_client, **kwargs):
        disabled.append(kwargs)

    monkeypatch.setattr(status_posts, "get_server_resources", resources)
    monkeypatch.setattr(status_posts, "_edit_existing_message", missing_message)
    monkeypatch.setattr(status_posts, "_disable_and_notify", stop)
    monkeypatch.setattr(status_posts.discord, "NotFound", FakeNotFound)

    asyncio.run(status_posts.refresh_status_message(object(), dict(SUBSCRIPTION)))

    assert disabled
    assert disabled[0]["subscription_id"] == SUBSCRIPTION["subscription_id"]
    assert completions == []


def test_discord_retry_after_is_respected_by_adaptive_status_cadence(monkeypatch):
    edits, completions = _patch_common(monkeypatch)
    provider_updates = []
    monkeypatch.setattr(
        status_posts, "update_hosting_monitoring_provider_state",
        lambda **kwargs: provider_updates.append(kwargs),
    )

    class FakeRateLimited(Exception):
        status = 429
        retry_after = 1800

    async def resources(_origin, _token, _identifier):
        return {"current_state": "running", "resources": {}}

    async def rate_limited(*_args, **_kwargs):
        raise FakeRateLimited("rate limited")

    monkeypatch.setattr(status_posts, "get_server_resources", resources)
    monkeypatch.setattr(status_posts, "_edit_existing_message", rate_limited)
    monkeypatch.setattr(status_posts.discord, "HTTPException", FakeRateLimited)

    asyncio.run(status_posts.refresh_status_message(object(), dict(SUBSCRIPTION)))

    assert completions[0]["state"] == "inconclusive"
    assert completions[0]["success"] is False
    assert completions[0]["effective_interval_seconds"] == 1800
    assert len(provider_updates) == 1
    assert provider_updates[0]["failed"] is False
    assert "retry_after_until" not in provider_updates[0]



def test_automatic_revocation_marks_public_status_stale_before_disabling(monkeypatch):
    edits = []
    disabled = []
    notices = []
    monkeypatch.setattr(status_posts, "get_database_path", lambda: Path("/tmp/status-test.sqlite"))
    async def current(_subscription_id, _token):
        return True
    async def edit(_client, guild, channel, message, body):
        edits.append((guild, channel, message, body))
    async def notify(_client, discord_user_id, reason):
        notices.append((discord_user_id, reason))
    def disable(**kwargs):
        disabled.append(kwargs)
        return True
    monkeypatch.setattr(status_posts, "_lease_is_current", current)
    monkeypatch.setattr(status_posts, "_edit_existing_message", edit)
    monkeypatch.setattr(status_posts, "_notify_customer", notify)
    monkeypatch.setattr(status_posts, "disable_discord_server_status_subscription", disable)

    asyncio.run(status_posts._disable_and_notify(
        object(),
        subscription_id=7,
        discord_user_id="12345678901234567",
        guild_id="22345678901234567",
        lease_token="a" * 32,
        channel_id="32345678901234567",
        message_id="42345678901234567",
        server_name="My server",
        reason="The linked Game Panel account is no longer available.",
    ))

    assert len(edits) == 1
    assert edits[0][:3] == ("22345678901234567", "32345678901234567", "42345678901234567")
    assert "\\nTracking stopped" not in edits[0][3]
    assert "\nTracking stopped" in edits[0][3]
    assert "last confirmed status may now be stale" in edits[0][3]
    assert len(disabled) == 1
    assert disabled[0]["expected_lease_token"] == "a" * 32
    assert len(notices) == 1



def test_panel_rate_limit_updates_shared_provider_backoff(monkeypatch):
    edits, completions = _patch_common(monkeypatch)
    provider_updates = []

    async def rate_limited(_origin, _token, _identifier):
        raise status_posts.PterodactylRateLimitError(1200)

    monkeypatch.setattr(
        status_posts, "update_hosting_monitoring_provider_state",
        lambda **kwargs: provider_updates.append(kwargs),
    )
    monkeypatch.setattr(status_posts, "get_server_resources", rate_limited)

    asyncio.run(status_posts.refresh_status_message(object(), dict(SUBSCRIPTION)))

    assert completions[0]["state"] == "inconclusive"
    assert len(provider_updates) == 1
    assert provider_updates[0]["failed"] is True
    assert provider_updates[0]["retry_after_until"] > datetime.now(UTC)



def test_forbidden_membership_lookup_is_inconclusive_not_customer_departure(monkeypatch):
    class Forbidden(Exception):
        pass

    monkeypatch.setattr(status_posts.discord, "Forbidden", Forbidden)

    class Guild:
        async def fetch_member(self, _member_id):
            raise Forbidden("missing permission")

    class Client:
        def get_guild(self, _guild_id):
            return Guild()

    result = asyncio.run(status_posts._customer_is_guild_member(
        Client(), "22345678901234567", "12345678901234567"
    ))
    assert result is None



def test_lost_channel_edit_permission_disables_status_post(monkeypatch):
    edits, completions = _patch_common(monkeypatch)
    disabled = []

    class FakeForbidden(Exception):
        pass

    async def resources(_origin, _token, _identifier):
        return {"current_state": "running", "resources": {}}

    async def forbidden_edit(*_args, **_kwargs):
        raise FakeForbidden("missing channel permission")

    async def stop(_client, **kwargs):
        disabled.append(kwargs)

    monkeypatch.setattr(status_posts, "get_server_resources", resources)
    monkeypatch.setattr(status_posts, "_edit_existing_message", forbidden_edit)
    monkeypatch.setattr(status_posts, "_disable_and_notify", stop)
    monkeypatch.setattr(status_posts.discord, "Forbidden", FakeForbidden)

    asyncio.run(status_posts.refresh_status_message(object(), dict(SUBSCRIPTION)))

    assert len(disabled) == 1
    assert disabled[0]["lease_token"] == SUBSCRIPTION["lease_token"]
    assert completions == []
    assert edits == []



def test_discord_status_post_setting_is_disabled_by_default():
    from orinoco.admin.settings_catalog import SETTINGS

    setting = next(item for item in SETTINGS if item.key == "discord.status_posts_enabled")
    assert setting.kind == "boolean"
    assert setting.environment_name == "ORINOCO_DISCORD_STATUS_POSTS_ENABLED"
    assert setting.default is False


def test_discord_status_worker_is_opt_in_and_outside_the_llm_queue():
    from pathlib import Path

    source = Path("orinoco/discord/worker.py").read_text(encoding="utf-8")
    loop = source[source.index("async def _discord_server_status_loop"):source.index("async def _hosting_notification_loop")]
    assert 'get_runtime_setting("discord.status_posts_enabled")' in loop
    assert "should_defer_status_work()" in loop
    assert "claim_due_discord_server_status_subscriptions" in loop
    assert "refresh_status_message(self, item)" in loop
    assert "run_chat_turn(" not in loop


def test_discord_status_commands_are_guild_scoped_and_customer_owned():
    from pathlib import Path

    source = Path("orinoco/discord/worker.py").read_text(encoding="utf-8")
    start = source.index('name="status_post"')
    end = source.index('@self.tree.command(name="unlink"', start)
    commands = source[start:end]
    assert commands.count("@app_commands.guild_only()") == 2
    assert 'get_runtime_setting("discord.status_posts_enabled")' in commands
    assert "permissions.view_channel" in commands
    assert "permissions.send_messages" in commands
    assert "permissions.read_message_history" in commands
    assert "list_accessible_servers(current_origin, token)" in commands
    assert "list_discord_server_status_subscriptions" in commands
    assert "discord_user_id=discord_id" in commands
    assert "allowed_mentions=discord.AllowedMentions.none()" in commands



def test_discord_status_post_commands_are_registered(monkeypatch):
    import pytest

    pytest.importorskip("discord")
    from orinoco.discord import worker

    settings = {
        "discord.dm_support_enabled": False,
        "discord.status_posts_enabled": False,
        "discord.user_rate_limit": 5,
        "discord.channel_rate_limit": 5,
        "discord.ack_delay_seconds": 0.0,
        "discord.ack_processing_message": "processing",
        "discord.ack_queued_message": "queued",
        "discord.ack_error_message": "error",
        "discord.reassurance_enabled": False,
        "discord.reassurance_delay_seconds": 30,
        "discord.reassurance_message_en": "still working",
        "discord.reassurance_message_cy": "dal yn gweithio",
    }
    monkeypatch.setattr(worker, "list_discord_channel_policies", lambda **_kwargs: [])
    monkeypatch.setattr(worker, "get_runtime_setting", lambda key: settings[key])
    client = worker.OrinocoDiscordClient()
    client._register_commands()

    assert client.tree.get_command("status_post") is not None
    assert client.tree.get_command("status_post_off") is not None



def test_status_post_commands_are_guild_scoped_and_check_customer_permissions():
    import ast
    from pathlib import Path

    source = Path("orinoco/discord/worker.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    commands = {
        node.name: node
        for node in ast.walk(tree)
        if isinstance(node, ast.AsyncFunctionDef)
        and node.name in {"status_post", "status_post_off"}
    }
    assert set(commands) == {"status_post", "status_post_off"}

    setup = commands["status_post"]
    stop = commands["status_post_off"]
    for node in (setup, stop):
        decorators = [ast.unparse(item) for item in node.decorator_list]
        assert "app_commands.guild_only()" in decorators

    setup_source = ast.get_source_segment(source, setup)
    assert "discord.status_posts_enabled" in setup_source
    assert "acquire_hosting_monitoring_capacity_lease" in setup_source
    assert "release_hosting_monitoring_capacity_lease" in setup_source
    assert "update_hosting_monitoring_provider_state" in setup_source
    assert "PterodactylRateLimitError" in setup_source
    assert "lease_seconds=180" in setup_source
    assert "finally:" in setup_source
    assert "permissions.view_channel" in setup_source
    assert "permissions.send_messages" in setup_source
    assert "permissions.read_message_history" in setup_source
    assert "list_accessible_servers(current_origin, token)" in setup_source
    assert 'sanitize_status_server_name(target.get("name"))' in setup_source
    assert "enable_discord_server_status_subscription" in setup_source
    assert "set_discord_server_status_message" in setup_source
    assert "allowed_mentions=discord.AllowedMentions.none()" in setup_source
    assert "await post.delete()" in setup_source
    assert "Nothing was posted" in setup_source

    stop_source = ast.get_source_segment(source, stop)
    assert "list_discord_server_status_subscriptions" in stop_source
    assert "discord_user_id=discord_id" in stop_source
    assert "guild_id=str(interaction.guild_id)" in stop_source
    assert "disable_discord_server_status_subscription" in stop_source
    assert 'str(item["guild_id"])' not in stop_source
    assert 'str(item["channel_id"]) == str(interaction.channel_id)' in stop_source
    assert 'str(item["server_identifier"]) == server_identifier' in stop_source
    assert "discord.status_posts_enabled" not in stop_source


def test_status_post_worker_task_is_cancelled_on_shutdown():
    from pathlib import Path

    source = Path("orinoco/discord/worker.py").read_text(encoding="utf-8")
    close = source[source.index("    async def close(self)"):source.index("    async def _discord_server_status_loop")]
    assert "background_tasks.append(self.status_post_task)" in close
    assert "self.status_post_task = None" in close
