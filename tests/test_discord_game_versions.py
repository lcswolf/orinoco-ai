import asyncio

from orinoco.discord import game_versions


def test_bedrock_latest_release_uses_official_provider_and_never_java(monkeypatch):
    calls = []

    async def fake_bedrock_refresh(*, database_path=None):
        calls.append(database_path)
        return {
            "latest_release": "26.71",
            "release_type": "hotfix",
            "published_at": "15 December 2026",
            "platform_rollout_pending": True,
            "server_package_version": None,
            "server_package_verified": False,
            "stale": False,
            "sources": ["https://feedback.minecraft.net/releases", "https://www.minecraft.net/server"],
        }

    async def unexpected_java_refresh(**kwargs):
        raise AssertionError("Bedrock must not use the Java release provider")

    monkeypatch.setattr(game_versions, "refresh_bedrock_release_intelligence", fake_bedrock_refresh)
    monkeypatch.setattr(game_versions, "refresh_java_release_intelligence", unexpected_java_refresh)
    message = "What is the latest Minecraft Bedrock version?"
    assert game_versions.is_bedrock_release_request(message)
    reference, guidance = asyncio.run(
        game_versions.build_discord_game_version_context(message, database_path="test.sqlite3")
    )
    assert calls == ["test.sqlite3"]
    assert "Latest published Minecraft Bedrock client version: **26.71**" in reference
    assert "rolling out as each platform approves it" in reference
    assert "did not expose a verifiable" in reference
    assert "Never infer the server package version" in guidance


def test_bedrock_release_detection_handles_natural_word_order():
    messages = (
        "What's the latest Minecraft version for Bedrock?",
        "What is the current Minecraft version on Bedrock?",
        "Which Bedrock version is newest?",
        "Beth yw'r fersiwn Minecraft ddiweddaraf ar gyfer Bedrock?",
    )
    for message in messages:
        assert game_versions.is_bedrock_release_request(message)
        assert not game_versions.is_java_release_request(message)


def test_bedrock_latest_release_lookup_failure_returns_no_guess_guardrail(monkeypatch):
    async def failed_refresh(**kwargs):
        raise RuntimeError("provider unavailable")

    monkeypatch.setattr(game_versions, "refresh_bedrock_release_intelligence", failed_refresh)
    reference, guidance = asyncio.run(
        game_versions.build_discord_game_version_context(
            "What is the latest Minecraft Bedrock version?"
        )
    )
    assert reference is None
    assert "Do not guess" in guidance
    assert "cannot be verified" in guidance


def test_bedrock_latest_release_guardrail_is_welsh(monkeypatch):
    async def fake_refresh(**kwargs):
        return {
            "latest_release": "26.71",
            "release_type": "hotfix",
            "platform_rollout_pending": True,
            "server_package_version": None,
            "server_package_verified": False,
            "stale": False,
            "sources": ["https://feedback.minecraft.net/releases"],
        }

    monkeypatch.setattr(game_versions, "refresh_bedrock_release_intelligence", fake_refresh)
    reference, guidance = asyncio.run(
        game_versions.build_discord_game_version_context(
            "Beth yw fersiwn ddiweddaraf Minecraft Bedrock?"
        )
    )
    assert "Fersiwn Minecraft Bedrock diweddaraf" in reference
    assert "fesul platfform" in reference
    assert "fersiwn y cleient" in reference


def test_java_release_reference_uses_provider_result_and_passes_database(monkeypatch):
    calls = []

    async def fake_refresh(*, database_path=None):
        calls.append(database_path)
        return {
            "latest_release": "26.3",
            "latest_snapshot": "26.4-pre-3",
            "paper_stable_build": 18,
            "stale": False,
            "sources": ["https://official.example/mojang", "https://official.example/paper"],
        }

    monkeypatch.setattr(game_versions, "refresh_java_release_intelligence", fake_refresh)
    reference, guidance = asyncio.run(
        game_versions.build_discord_game_version_context(
            "What is the latest Minecraft Java version?",
            database_path="test.sqlite3",
        )
    )
    assert calls == ["test.sqlite3"]
    assert "Latest stable Minecraft Java release: **26.3**." in reference
    assert "Paper stable build for 26.3: **18**." in reference
    assert "https://official.example/mojang" in reference
    assert "no server update occurred" in guidance


def test_java_release_lookup_failure_returns_no_guess_guardrail(monkeypatch):
    async def failed_refresh(**kwargs):
        raise RuntimeError("provider unavailable")

    monkeypatch.setattr(game_versions, "refresh_java_release_intelligence", failed_refresh)
    reference, guidance = asyncio.run(
        game_versions.build_discord_game_version_context(
            "What is the latest Minecraft Java version?"
        )
    )
    assert reference is None
    assert "Do not guess" in guidance
    assert "cannot verify the latest release" in guidance


def test_unrelated_questions_do_not_trigger_game_release_lookup(monkeypatch):
    async def unexpected_refresh(**kwargs):
        raise AssertionError("No lookup expected")

    monkeypatch.setattr(game_versions, "refresh_java_release_intelligence", unexpected_refresh)
    assert asyncio.run(
        game_versions.build_discord_game_version_context(
            "How do I whitelist a player on my Minecraft server?"
        )
    ) == (None, None)
