from __future__ import annotations

import asyncio
import json
import sqlite3

import httpx
import pytest

from orinoco.game_version_intelligence import (
    GameVersionError,
    _parse_manifest,
    _parse_paper_builds,
    _parse_purpur_build,
    _parse_fabric_loader,
    _parse_forge_promotions,
    _parse_neoforge_maven_metadata,
    format_java_release_summary,
    get_cached_java_release_intelligence,
    is_java_release_request,
    refresh_java_release_intelligence,
)


def test_manifest_parser_uses_latest_release_and_keeps_snapshot_separate():
    release, snapshot, released = _parse_manifest({
        "latest": {"release": "26.3", "snapshot": "26.4-pre-3"},
        "versions": [
            {"id": "26.4-pre-3", "type": "snapshot", "releaseTime": "2026-12-01T00:00:00Z"},
            {"id": "26.3", "type": "release", "releaseTime": "2026-11-01T00:00:00Z"},
        ],
    })
    assert (release, snapshot, released) == ("26.3", "26.4-pre-3", "2026-11-01T00:00:00Z")


@pytest.mark.parametrize("payload", [None, [], {}, {"latest": {}, "versions": []}])
def test_manifest_parser_rejects_invalid_payload(payload):
    with pytest.raises(GameVersionError):
        _parse_manifest(payload)


def test_paper_build_parser_ignores_non_stable_and_invalid_ids():
    assert _parse_paper_builds([
        {"id": 999, "channel": "ALPHA", "time": "bad"},
        {"id": True, "channel": "STABLE"},
        {"id": 42, "channel": "STABLE", "time": "2026-12-01T00:00:00Z"},
    ]) == (42, "2026-12-01T00:00:00Z")


def test_paper_build_parser_does_not_fall_back_to_prerelease():
    assert _parse_paper_builds([{"id": 99, "channel": "BETA"}]) == (None, None)


def test_purpur_parser_requires_matching_project_and_game_version():
    payload = {"project": "purpur", "version": "26.3", "builds": {"latest": "2450", "all": [2450]}}
    assert _parse_purpur_build(payload, expected_version="26.3") == 2450
    with pytest.raises(GameVersionError, match="unexpected project"):
        _parse_purpur_build(payload | {"project": "paper"}, expected_version="26.3")
    with pytest.raises(GameVersionError, match="unexpected Minecraft version"):
        _parse_purpur_build(payload | {"version": "26.2"}, expected_version="26.3")
    assert _parse_purpur_build(payload | {"builds": {"latest": "unknown"}}, expected_version="26.3") is None


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload
        self.headers = {"content-type": "application/xml" if isinstance(payload, str) else "application/json"}

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return None

    def raise_for_status(self):
        return None

    async def aiter_bytes(self):
        yield self.payload.encode() if isinstance(self.payload, str) else json.dumps(self.payload).encode()


class FakeClient:
    def __init__(self, responses):
        self.responses = list(responses)
        self.urls = []

    def stream(self, method, url):
        self.urls.append(url)
        return FakeResponse(self.responses.pop(0))


def test_refresh_fetches_mojang_then_paper_stable_and_caches(tmp_path):
    db = tmp_path / "orinoco.sqlite3"
    fake = FakeClient([
        {"latest": {"release": "26.3", "snapshot": "26.4-pre-3"},
         "versions": [{"id": "26.3", "type": "release", "releaseTime": "2026-11-01T00:00:00Z"}]},
        {"project": {"id": "paper", "name": "Paper"}, "versions": {"26.3": ["26.3"]}},
        [{"id": 18, "channel": "STABLE", "time": "2026-12-01T00:00:00Z"}],
        {"project": "purpur", "version": "26.3", "builds": {"latest": "2450", "all": [2450]}},
        [{"loader": {"version": "0.20.1", "stable": True}, "intermediary": {"version": "26.3", "stable": True}}],
        {"promos": {"26.3-latest": "66.1.12", "26.3-recommended": "66.1.12", "26.2-latest": "65.1.9"}},
        "<metadata><groupId>net.neoforged</groupId><artifactId>neoforge</artifactId><versioning><versions><version>26.3.0.9</version><version>26.3.0.119</version><version>26.3.0.120-beta</version><version>26.2.0.130</version></versions></versioning></metadata>",
    ])
    result = asyncio.run(refresh_java_release_intelligence(database_path=db, client=fake))
    assert result["latest_release"] == "26.3"
    assert result["latest_snapshot"] == "26.4-pre-3"
    assert result["paper_stable_build"] == 18
    assert result["purpur_version"] == "26.3"
    assert result["purpur_latest_build"] == 2450
    assert result["purpur_available"] is True
    assert result["fabric_loader_version"] == "0.20.1"
    assert result["fabric_available"] is True
    assert result["forge_available"] is True
    assert result["forge_game_version"] == "26.3"
    assert result["forge_latest_version"] == "66.1.12"
    assert result["forge_recommended_version"] == "66.1.12"
    assert result["neoforge_available"] is True
    assert result["neoforge_game_version"] == "26.3"
    assert result["neoforge_version"] == "26.3.0.119"
    assert result["neoforge_prerelease_version"] == "26.3.0.120-beta"
    summary = format_java_release_summary(result)
    assert "Forge recommended build for 26.3: **66.1.12**." in summary
    assert "Forge latest build for 26.3: **66.1.12**." in summary
    assert "Latest stable NeoForge for 26.3: **26.3.0.119**." in summary
    assert "NeoForge prerelease/beta for 26.3 (not stable): **26.3.0.120-beta**." in summary
    assert fake.urls[-3] == "https://meta.fabricmc.net/v2/versions/loader/26.3"
    assert fake.urls[-2] == "https://files.minecraftforge.net/net/minecraftforge/forge/promotions_slim.json"
    assert fake.urls[-1] == "https://maven.neoforged.net/releases/net/neoforged/neoforge/maven-metadata.xml"
    assert len(fake.urls) == 7
    cached = get_cached_java_release_intelligence(database_path=db)
    assert cached["latest_release"] == "26.3"
    assert cached["stale"] is False

    unused_client = FakeClient([])
    reused = asyncio.run(
        refresh_java_release_intelligence(database_path=db, client=unused_client)
    )
    assert reused["latest_release"] == "26.3"
    assert unused_client.urls == []



@pytest.mark.parametrize("failure_url", [
    "https://fill.papermc.io/v3/projects/paper",
    "https://fill.papermc.io/v3/projects/paper/versions/26.3/builds?channel=STABLE",
])
def test_refresh_preserves_verified_mojang_release_when_paper_is_unavailable(tmp_path, failure_url):
    db = tmp_path / "orinoco.sqlite3"
    manifest = {
        "latest": {"release": "26.3", "snapshot": "26.4-pre-3"},
        "versions": [{"id": "26.3", "type": "release", "releaseTime": "2026-11-01T00:00:00Z"}],
    }
    project = {"project": {"id": "paper", "name": "Paper"}}
    builds = [{"id": 18, "channel": "STABLE", "time": "2026-12-01T00:00:00Z"}]
    purpur = {"project": "purpur", "version": "26.3", "builds": {"latest": "2450"}}

    class PartiallyUnavailableClient:
        def stream(self, method, url):
            if url == failure_url:
                raise httpx.ConnectError("PaperMC temporarily unavailable")
            if url == "https://piston-meta.mojang.com/mc/game/version_manifest_v2.json":
                return FakeResponse(manifest)
            if url == "https://fill.papermc.io/v3/projects/paper":
                return FakeResponse(project)
            if url == "https://fill.papermc.io/v3/projects/paper/versions/26.3/builds?channel=STABLE":
                return FakeResponse(builds)
            return FakeResponse(purpur)

    result = asyncio.run(refresh_java_release_intelligence(
        database_path=db, client=PartiallyUnavailableClient()
    ))
    assert result["latest_release"] == "26.3"
    assert result["latest_snapshot"] == "26.4-pre-3"
    assert result["paper_available"] is False
    assert result["paper_stable_build"] is None
    assert result["purpur_latest_build"] == 2450
    assert result["purpur_available"] is True
    assert result["stale"] is False
    summary = format_java_release_summary(result)
    assert "Latest stable Minecraft Java release: **26.3**." in summary
    assert "Paper build information is temporarily unavailable" in summary
    assert "no server update" in summary
    cached = get_cached_java_release_intelligence(database_path=db)
    assert cached["latest_release"] == "26.3"
    assert cached["paper_available"] is False


def test_refresh_keeps_last_known_good_when_upstream_fails(tmp_path):
    db = tmp_path / "orinoco.sqlite3"
    fake = FakeClient([
        {"latest": {"release": "26.3", "snapshot": None},
         "versions": [{"id": "26.3", "type": "release"}]},
        {"project": {"id": "paper"}},
        [{"id": 18, "channel": "STABLE"}],
        {"project": "purpur", "version": "26.3", "builds": {"latest": "2450"}},
        [{"loader": {"version": "0.20.1", "stable": True}, "intermediary": {"version": "26.3"}}],
        {"promos": {"26.3-latest": "66.1.12", "26.3-recommended": "66.1.10"}},
        "<metadata><groupId>net.neoforged</groupId><artifactId>neoforge</artifactId><versioning><versions><version>26.3.0.9</version><version>26.3.0.119</version><version>26.3.0.120-beta</version><version>26.2.0.130</version></versions></versioning></metadata>",
    ])
    original = asyncio.run(refresh_java_release_intelligence(database_path=db, client=fake))
    # The cache reader derives freshness from the expiry stored in its JSON
    # payload, so update both persisted representations consistently.
    expired_at = "2000-01-01T00:00:00+00:00"
    with sqlite3.connect(db) as connection:
        row = connection.execute(
            "SELECT payload_json FROM upstream_intelligence_cache WHERE cache_key=?",
            ("minecraft_java_release_intelligence",),
        ).fetchone()
        payload = json.loads(row[0])
        payload["expires_at"] = expired_at
        connection.execute(
            "UPDATE upstream_intelligence_cache SET payload_json=?, expires_at=? "
            "WHERE cache_key=?",
            (json.dumps(payload), expired_at, "minecraft_java_release_intelligence"),
        )

    class BrokenClient:
        def stream(self, method, url):
            raise httpx.ConnectError("offline")

    stale = asyncio.run(refresh_java_release_intelligence(database_path=db, client=BrokenClient()))
    assert stale["latest_release"] == original["latest_release"]
    assert stale["stale"] is True


def test_summary_discloses_stale_data_and_no_automatic_update():
    answer = format_java_release_summary({
        "latest_release": "26.3", "latest_snapshot": "26.4-pre-3",
        "paper_stable_build": None, "purpur_latest_build": 2450, "purpur_available": True, "stale": True,
    })
    assert "cached data" in answer
    assert "no server update" in answer
    assert "No stable Paper build" in answer
    assert "Purpur latest build for 26.3: **2450**." in answer

def test_refresh_keeps_verified_release_when_purpur_is_unavailable(tmp_path):
    db = tmp_path / "orinoco.sqlite3"
    manifest = {
        "latest": {"release": "26.3", "snapshot": None},
        "versions": [{"id": "26.3", "type": "release"}],
    }
    project = {"project": {"id": "paper"}}
    builds = [{"id": 18, "channel": "STABLE"}]

    class PurpurUnavailableClient:
        def stream(self, method, url):
            if url == "https://api.purpurmc.org/v2/purpur/26.3":
                raise httpx.ConnectError("Purpur temporarily unavailable")
            if url == "https://piston-meta.mojang.com/mc/game/version_manifest_v2.json":
                return FakeResponse(manifest)
            if url == "https://fill.papermc.io/v3/projects/paper":
                return FakeResponse(project)
            return FakeResponse(builds)

    result = asyncio.run(refresh_java_release_intelligence(
        database_path=db, client=PurpurUnavailableClient()
    ))
    assert result["latest_release"] == "26.3"
    assert result["paper_stable_build"] == 18
    assert result["purpur_available"] is False
    assert result["purpur_latest_build"] is None
    assert "Purpur build information is temporarily unavailable" in format_java_release_summary(result)



def test_refresh_keeps_verified_release_when_fabric_meta_is_unavailable(tmp_path):
    db = tmp_path / "orinoco.sqlite3"
    manifest = {
        "latest": {"release": "26.3", "snapshot": None},
        "versions": [{"id": "26.3", "type": "release"}],
    }
    project = {"project": {"id": "paper"}}
    builds = [{"id": 18, "channel": "STABLE"}]
    purpur = {"project": "purpur", "version": "26.3", "builds": {"latest": "2450"}}

    class FabricUnavailableClient:
        def stream(self, method, url):
            if url == "https://meta.fabricmc.net/v2/versions/loader/26.3":
                raise httpx.ConnectError("Fabric Meta temporarily unavailable")
            if url == "https://piston-meta.mojang.com/mc/game/version_manifest_v2.json":
                return FakeResponse(manifest)
            if url == "https://fill.papermc.io/v3/projects/paper":
                return FakeResponse(project)
            if url == "https://fill.papermc.io/v3/projects/paper/versions/26.3/builds?channel=STABLE":
                return FakeResponse(builds)
            return FakeResponse(purpur)

    result = asyncio.run(refresh_java_release_intelligence(
        database_path=db, client=FabricUnavailableClient()
    ))
    assert result["latest_release"] == "26.3"
    assert result["purpur_latest_build"] == 2450
    assert result["fabric_available"] is False
    assert result["fabric_loader_version"] is None
    assert "Fabric Loader information is temporarily unavailable" in format_java_release_summary(result)

def test_legacy_cached_java_record_does_not_claim_purpur_was_checked():
    answer = format_java_release_summary({
        "latest_release": "26.3",
        "latest_snapshot": None,
        "paper_stable_build": 18,
        "paper_available": True,
    })
    assert "Purpur build information is temporarily unavailable" in answer


def test_fabric_loader_parser_requires_stable_loader_and_intermediary_metadata():
    payload = [
        {"loader": {"version": "0.21.0-beta", "stable": False}, "intermediary": {"version": "0.0.0"}},
        {"loader": {"version": "0.20.1", "stable": True}, "intermediary": {"version": "0.0.0"}},
    ]
    assert _parse_fabric_loader(payload) == "0.20.1"
    assert _parse_fabric_loader([{"loader": {"version": "0.20.1", "stable": False}, "intermediary": {"version": "0.0.0"}}]) is None
    with pytest.raises(GameVersionError, match="invalid loader list"):
        _parse_fabric_loader({})
    with pytest.raises(GameVersionError, match="invalid loader metadata"):
        _parse_fabric_loader([{"id": 18}])


def test_forge_promotion_parser_uses_exact_game_version_and_distinguishes_channels():
    payload = {"promos": {
        "26.3-latest": "66.1.12",
        "26.3-recommended": "66.1.10",
        "26.2-latest": "65.1.9",
    }}
    assert _parse_forge_promotions(payload, expected_version="26.3") == ("66.1.12", "66.1.10")
    assert _parse_forge_promotions(payload, expected_version="26.2") == ("65.1.9", None)
    assert _parse_forge_promotions({"promos": {}}, expected_version="26.3") == (None, None)
    with pytest.raises(GameVersionError, match="invalid promotions"):
        _parse_forge_promotions([], expected_version="26.3")
    with pytest.raises(GameVersionError, match="invalid promotion value"):
        _parse_forge_promotions({"promos": {"26.3-latest": "../../unsafe"}}, expected_version="26.3")


def test_refresh_keeps_verified_release_when_forge_promotions_are_unavailable(tmp_path):
    db = tmp_path / "orinoco.sqlite3"
    manifest = {"latest": {"release": "26.3", "snapshot": None}, "versions": [{"id": "26.3", "type": "release"}]}
    project = {"project": {"id": "paper"}}
    builds = [{"id": 18, "channel": "STABLE"}]
    purpur = {"project": "purpur", "version": "26.3", "builds": {"latest": "2450"}}
    fabric = [{"loader": {"version": "0.20.1", "stable": True}, "intermediary": {"version": "26.3"}}]

    class ForgeUnavailableClient:
        def stream(self, method, url):
            if url == "https://files.minecraftforge.net/net/minecraftforge/forge/promotions_slim.json":
                raise httpx.ConnectError("Forge promotions temporarily unavailable")
            if url == "https://piston-meta.mojang.com/mc/game/version_manifest_v2.json":
                return FakeResponse(manifest)
            if url == "https://fill.papermc.io/v3/projects/paper":
                return FakeResponse(project)
            if url == "https://fill.papermc.io/v3/projects/paper/versions/26.3/builds?channel=STABLE":
                return FakeResponse(builds)
            if url == "https://api.purpurmc.org/v2/purpur/26.3":
                return FakeResponse(purpur)
            return FakeResponse(fabric)

    result = asyncio.run(refresh_java_release_intelligence(database_path=db, client=ForgeUnavailableClient()))
    assert result["latest_release"] == "26.3"
    assert result["paper_stable_build"] == 18
    assert result["purpur_latest_build"] == 2450
    assert result["fabric_loader_version"] == "0.20.1"
    assert result["forge_available"] is False
    assert result["forge_latest_version"] is None
    assert "Forge build information is temporarily unavailable" in format_java_release_summary(result)


def test_refresh_keeps_verified_release_when_neoforge_maven_is_unavailable(tmp_path):
    db = tmp_path / "orinoco.sqlite3"
    manifest = {"latest": {"release": "26.3", "snapshot": None}, "versions": [{"id": "26.3", "type": "release"}]}
    project = {"project": {"id": "paper"}}
    builds = [{"id": 18, "channel": "STABLE"}]
    purpur = {"project": "purpur", "version": "26.3", "builds": {"latest": "2450"}}
    fabric = [{"loader": {"version": "0.20.1", "stable": True}, "intermediary": {"version": "26.3"}}]
    forge = {"promos": {"26.3-latest": "66.1.12"}}

    class NeoForgeUnavailableClient:
        def stream(self, method, url):
            if url == "https://maven.neoforged.net/releases/net/neoforged/neoforge/maven-metadata.xml":
                raise httpx.ConnectError("NeoForge Maven temporarily unavailable")
            if url == "https://piston-meta.mojang.com/mc/game/version_manifest_v2.json":
                return FakeResponse(manifest)
            if url == "https://fill.papermc.io/v3/projects/paper":
                return FakeResponse(project)
            if url == "https://fill.papermc.io/v3/projects/paper/versions/26.3/builds?channel=STABLE":
                return FakeResponse(builds)
            if url == "https://api.purpurmc.org/v2/purpur/26.3":
                return FakeResponse(purpur)
            if url == "https://meta.fabricmc.net/v2/versions/loader/26.3":
                return FakeResponse(fabric)
            return FakeResponse(forge)

    result = asyncio.run(refresh_java_release_intelligence(database_path=db, client=NeoForgeUnavailableClient()))
    assert result["latest_release"] == "26.3"
    assert result["forge_latest_version"] == "66.1.12"
    assert result["neoforge_available"] is False
    assert result["neoforge_version"] is None
    assert "NeoForge metadata is temporarily unavailable" in format_java_release_summary(result)


def test_neoforge_parser_maps_legacy_and_new_minecraft_version_schemes():
    metadata = """<metadata><versioning><versions>
      <version>21.1.200</version><version>21.1.234</version>
      <version>21.2.1</version><version>26.1.0.5-beta</version>
    </versions></versioning></metadata>"""
    assert _parse_neoforge_maven_metadata(metadata, expected_version="1.21.1") == ("21.1.234", None)
    assert _parse_neoforge_maven_metadata(metadata, expected_version="26.1") == (None, "26.1.0.5-beta")
    assert _parse_neoforge_maven_metadata(metadata, expected_version="26.3") == (None, None)


def test_neoforge_parser_rejects_invalid_xml_and_version_input():
    with pytest.raises(GameVersionError, match="invalid Maven metadata"):
        _parse_neoforge_maven_metadata("<metadata>", expected_version="26.3")
    with pytest.raises(GameVersionError, match="invalid for NeoForge"):
        _parse_neoforge_maven_metadata("<metadata/>", expected_version="../26.3")


def test_java_release_request_detection_excludes_bedrock_and_general_questions():
    assert is_java_release_request("What is the latest Minecraft version?")
    assert is_java_release_request("What is the current Java Edition release?")
    assert is_java_release_request("Beth yw'r fersiwn ddiweddaraf o Minecraft?")
    assert is_java_release_request("Pa fersiwn Minecraft Java yw'r diweddaraf?")
    assert not is_java_release_request("What is the latest Minecraft Bedrock version?")
    assert not is_java_release_request("Beth yw fersiwn ddiweddaraf Minecraft Bedrock?")
    assert not is_java_release_request("How do I update my Minecraft server?")
    assert not is_java_release_request("What is the latest Rust version?")