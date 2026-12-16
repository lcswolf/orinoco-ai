import asyncio

from orinoco.discord import game_versions


def test_bedrock_latest_release_is_detected_and_not_looked_up(monkeypatch):
    async def unexpected_refresh(**kwargs):
        raise AssertionError("Bedrock must not use the Java release provider")

    monkeypatch.setattr(game_versions, "refresh_java_release_intelligence", unexpected_refresh)
    assert game_versions.is_bedrock_release_request(
        "What is the latest Minecraft Bedrock version?"
    )
    reference, guidance = asyncio.run(
        game_versions.build_discord_game_version_context(
            "What is the latest Minecraft Bedrock version?"
        )
    )
    assert reference is None
    assert "does not yet have a verified Bedrock release feed" in guidance
    assert "Do not guess" in guidance


def test_bedrock_latest_release_guardrail_is_welsh():
    _, guidance = asyncio.run(
        game_versions.build_discord_game_version_context(
            "Beth yw fersiwn ddiweddaraf Minecraft Bedrock?"
        )
    )
    assert "Nid oes gan Orinoco ffynhonnell Bedrock" in guidance
    assert "Peidiwch â dyfalu" in guidance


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
