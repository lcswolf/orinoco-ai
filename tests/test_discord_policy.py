"""Pure tests for Discord message policy, rate limits and reply splitting."""

from orinoco.discord.policy import DiscordRateLimiter, should_handle_message, split_discord_message


def test_discord_policy_defaults_to_deny_and_ignores_bots_webhooks_and_dms():
    enabled = {"enabled": True, "mode": "natural"}
    assert should_handle_message(
        guild_id=None, author_is_bot=False, webhook_id=None,
        policy=enabled, bot_mentioned=False, content="hello",
    ) is False
    assert should_handle_message(
        guild_id="1", author_is_bot=True, webhook_id=None,
        policy=enabled, bot_mentioned=False, content="hello",
    ) is False
    assert should_handle_message(
        guild_id="1", author_is_bot=False, webhook_id="2",
        policy=enabled, bot_mentioned=False, content="hello",
    ) is False
    assert should_handle_message(
        guild_id="1", author_is_bot=False, webhook_id=None,
        policy=None, bot_mentioned=True, content="hello",
    ) is False


def test_discord_channel_policy_recheck_honours_mode_changes():
    from orinoco.discord.policy import channel_policy_allows_message

    natural = {"enabled": True, "mode": "natural"}
    mention_only = {"enabled": True, "mode": "mention_only"}
    disabled = {"enabled": False, "mode": "natural"}

    assert channel_policy_allows_message(natural, bot_mentioned=False)
    assert channel_policy_allows_message(mention_only, bot_mentioned=True)
    assert not channel_policy_allows_message(mention_only, bot_mentioned=False)
    assert not channel_policy_allows_message(disabled, bot_mentioned=True)
    assert not channel_policy_allows_message(None, bot_mentioned=True)


def test_discord_worker_rechecks_current_mode_before_inference_and_reply():
    from pathlib import Path

    source = Path("orinoco/discord/worker.py").read_text(encoding="utf-8")
    assert source.count("channel_policy_allows_message(") >= 4
    assert "current_policy, bot_mentioned=self.user in message.mentions" in source


def test_discord_dms_are_permitted_only_when_explicitly_identified_as_dm():
    assert should_handle_message(
        guild_id=None, author_is_bot=False, webhook_id=None,
        policy=None, bot_mentioned=False, content="Can you help me?", is_dm=True,
    ) is True
    assert should_handle_message(
        guild_id=None, author_is_bot=False, webhook_id=None,
        policy=None, bot_mentioned=False, content="Can you help me?", is_dm=False,
    ) is False
    assert should_handle_message(
        guild_id=None, author_is_bot=True, webhook_id=None,
        policy=None, bot_mentioned=False, content="Can you help me?", is_dm=True,
    ) is False
    assert should_handle_message(
        guild_id=None, author_is_bot=False, webhook_id="2",
        policy=None, bot_mentioned=False, content="Can you help me?", is_dm=True,
    ) is False


def test_discord_mention_only_and_natural_channel_modes():
    mention_only = {"enabled": True, "mode": "mention_only"}
    natural = {"enabled": True, "mode": "natural"}
    args = {"guild_id": "1", "author_is_bot": False, "webhook_id": None, "content": "hello"}
    assert should_handle_message(**args, policy=mention_only, bot_mentioned=False) is False
    assert should_handle_message(**args, policy=mention_only, bot_mentioned=True) is True
    assert should_handle_message(**args, policy=natural, bot_mentioned=False) is True
    assert should_handle_message(**args, policy={"enabled": False, "mode": "natural"}, bot_mentioned=True) is False


def test_discord_rate_limiter_bounds_user_and_channel_traffic():
    limiter = DiscordRateLimiter(user_limit=2, channel_limit=3, window_seconds=60, max_keys=2)
    assert limiter.allow("user-a", "channel-a", now=100)
    assert limiter.allow("user-a", "channel-a", now=101)
    assert limiter.allow("user-b", "channel-a", now=102)
    assert limiter.allow("user-a", "channel-a", now=103) is False
    assert limiter.allow("user-c", "channel-a", now=104) is False
    assert limiter.allow("user-a", "channel-b", now=161) is True


def test_discord_reply_splitter_respects_message_limit():
    chunks = split_discord_message("paragraph one\n" + ("word " * 900), limit=100)
    assert all(0 < len(chunk) <= 100 for chunk in chunks)
    assert "paragraph one" in chunks[0]


def test_optional_discord_startup_is_a_noop_when_disabled(tmp_path):
    import os
    import subprocess

    environment = os.environ.copy()
    environment["ENABLE_DISCORD"] = "false"
    environment["ORINOCO_DATABASE_PATH"] = str(tmp_path / "discord-startup.sqlite3")
    environment.pop("DISCORD_TOKEN", None)
    result = subprocess.run(
        ["sh", "docker/discord-start.sh"],
        env=environment,
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert result.returncode == 0
    assert "disabled" in result.stdout.lower()
    assert "Preparing" not in result.stdout


def test_optional_discord_worker_source_parses_without_importing_discordpy():
    import ast
    from pathlib import Path

    source = Path("orinoco/discord/worker.py").read_text(encoding="utf-8")
    ast.parse(source)



def test_discord_startup_gate_uses_admin_setting_and_encrypted_credential(monkeypatch, tmp_path):
    from orinoco.discord import startup

    database = tmp_path / "startup.sqlite3"
    monkeypatch.setattr("orinoco.db.get_database_path", lambda: database)
    monkeypatch.setattr("orinoco.db.initialise_database", lambda path: None)
    monkeypatch.setattr("orinoco.runtime_settings.get_runtime_setting", lambda key: False)
    monkeypatch.setattr("orinoco.discord.credentials.discord_bot_token_configured", lambda: False)
    assert startup.discord_worker_startup_status() == "disabled"

    monkeypatch.setattr("orinoco.runtime_settings.get_runtime_setting", lambda key: True)
    assert startup.discord_worker_startup_status() == "missing_credential"

    monkeypatch.setattr("orinoco.discord.credentials.discord_bot_token_configured", lambda: True)
    assert startup.discord_worker_startup_status() == "enabled"


def test_discord_startup_script_checks_database_backed_configuration():
    from pathlib import Path

    source = Path("docker/discord-start.sh").read_text(encoding="utf-8")
    assert "python -m orinoco.discord.startup" in source
    assert 'case "$STARTUP_STATUS" in' in source
    assert 'DISCORD_TOKEN:-' not in source
    assert 'ENABLE_DISCORD:-' not in source
