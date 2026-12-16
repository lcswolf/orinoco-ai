from __future__ import annotations

import asyncio

from orinoco import game_release_context as release_context


def test_web_chat_java_question_uses_official_release_and_paper_data(monkeypatch):
    calls = []

    async def fake_refresh(*, database_path=None):
        calls.append(database_path)
        return {
            "latest_release": "26.4",
            "latest_snapshot": "26.5-pre-1",
            "paper_stable_build": 21,
            "stale": False,
            "sources": ["https://piston-meta.mojang.com/manifest.json", "https://fill.papermc.io/v3/projects/paper"],
        }

    monkeypatch.setattr(release_context, "refresh_java_release_intelligence", fake_refresh)
    reference, guidance = asyncio.run(
        release_context.build_minecraft_release_context(
            "What is the newest Minecraft Java version?", database_path="test.sqlite3"
        )
    )

    assert calls == ["test.sqlite3"]
    assert "Latest stable Minecraft Java release: **26.4**." in reference
    assert "Latest snapshot (not a stable release): **26.5-pre-1**." in reference
    assert "Paper stable build for 26.4: **21**." in reference
    assert "piston-meta.mojang.com" in reference
    assert "release-candidate details not present" in guidance


def test_natural_newest_java_wording_is_recognised(monkeypatch):
    assert release_context.is_java_release_request("What is the newest Minecraft Java version?")
    assert release_context.is_java_release_request("What is the newest Java version?")
    assert release_context.is_java_release_request("What is the newest Minecraft version?")


def test_web_chat_bedrock_question_never_uses_java_provider(monkeypatch):
    calls = []

    async def fake_refresh(*, database_path=None):
        calls.append(database_path)
        return {
            "latest_release": "26.71",
            "release_type": "hotfix",
            "published_at": "15 December 2026",
            "platform_rollout_pending": True,
            "server_package_version": None,
            "server_package_verified": False,
            "stale": False,
            "sources": ["https://feedback.minecraft.net/releases"],
        }

    async def unexpected_java(**kwargs):
        raise AssertionError("Bedrock must not call Java metadata")

    monkeypatch.setattr(release_context, "refresh_bedrock_release_intelligence", fake_refresh)
    monkeypatch.setattr(release_context, "refresh_java_release_intelligence", unexpected_java)
    reference, guidance = asyncio.run(
        release_context.build_minecraft_release_context(
            "What is the latest Minecraft Bedrock version?", database_path="test.sqlite3"
        )
    )

    assert calls == ["test.sqlite3"]
    assert "Latest published Minecraft Bedrock client version: **26.71**" in reference
    assert "Never infer the server package version" in guidance


def test_web_chat_release_lookup_failure_explicitly_prevents_guessing(monkeypatch):
    async def failed_refresh(**kwargs):
        raise RuntimeError("provider unavailable")

    monkeypatch.setattr(release_context, "refresh_java_release_intelligence", failed_refresh)
    reference, guidance = asyncio.run(
        release_context.build_minecraft_release_context("What is the latest Minecraft Java version?")
    )

    assert reference is None
    assert "Do not guess" in guidance
    assert "cannot be verified" in guidance


def test_bedrock_configuration_question_does_not_trigger_release_lookup(monkeypatch):
    assert not release_context.is_bedrock_release_request(
        "How do I change the Bedrock version on my server?"
    )


def test_unrelated_chat_does_not_trigger_release_lookup(monkeypatch):
    async def unexpected_refresh(**kwargs):
        raise AssertionError("No version lookup expected")

    monkeypatch.setattr(release_context, "refresh_java_release_intelligence", unexpected_refresh)
    assert asyncio.run(
        release_context.build_minecraft_release_context(
            "How do I whitelist a player on my Minecraft server?"
        )
    ) == (None, None)


def test_unqualified_latest_minecraft_question_defaults_to_java(monkeypatch):
    calls = []

    async def fake_refresh(*, database_path=None):
        calls.append(True)
        return {
            "latest_release": "26.4",
            "latest_snapshot": None,
            "paper_stable_build": None,
            "stale": False,
            "sources": ["https://piston-meta.mojang.com/manifest.json"],
        }

    async def unexpected_bedrock(**kwargs):
        raise AssertionError("Unqualified Minecraft version defaults to Java Edition")

    monkeypatch.setattr(release_context, "refresh_java_release_intelligence", fake_refresh)
    monkeypatch.setattr(release_context, "refresh_bedrock_release_intelligence", unexpected_bedrock)
    reference, _ = asyncio.run(
        release_context.build_minecraft_release_context("What is the newest Minecraft version?")
    )
    assert calls == [True]
    assert "Minecraft Java release" in reference
