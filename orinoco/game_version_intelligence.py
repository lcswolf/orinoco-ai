"""Read-only Minecraft Java, Paper and Purpur release intelligence.

The module reports upstream metadata only. It never downloads or installs server
software, changes a server version, or treats snapshots as stable releases.
"""
from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

from orinoco.db import _database, get_database_path

MOJANG_MANIFEST_URL = "https://piston-meta.mojang.com/mc/game/version_manifest_v2.json"
PAPER_PROJECT_URL = "https://fill.papermc.io/v3/projects/paper"
PAPER_BUILDS_URL = "https://fill.papermc.io/v3/projects/paper/versions/{version}/builds?channel=STABLE"
PURPUR_BUILDS_URL = "https://api.purpurmc.org/v2/purpur/{version}"
FABRIC_LOADER_URL = "https://meta.fabricmc.net/v2/versions/loader/{version}"
FORGE_PROMOTIONS_URL = "https://files.minecraftforge.net/net/minecraftforge/forge/promotions_slim.json"
NEOFORGE_MAVEN_METADATA_URL = "https://maven.neoforged.net/releases/net/neoforged/neoforge/maven-metadata.xml"
CACHE_KEY = "minecraft_java_release_intelligence"
CACHE_TTL = timedelta(hours=6)
MAX_RESPONSE_BYTES = 2 * 1024 * 1024
REQUEST_TIMEOUT = httpx.Timeout(12.0, connect=5.0)
USER_AGENT = "Orinoco-AI/0.1 (https://github.com/lcswolf/orinoco-ai)"


class GameVersionError(RuntimeError):
    """Raised when an upstream version feed is invalid or unavailable."""


@dataclass(frozen=True)
class ReleaseIntelligence:
    game: str
    edition: str
    latest_release: str
    latest_snapshot: str | None
    release_time: str | None
    manifest_url: str
    paper_version: str | None
    paper_stable_build: int | None
    paper_build_time: str | None
    paper_api_url: str
    paper_available: bool
    purpur_version: str | None
    purpur_latest_build: int | None
    purpur_api_url: str
    purpur_available: bool
    fabric_game_version: str | None
    fabric_loader_version: str | None
    fabric_api_url: str
    fabric_available: bool
    forge_game_version: str | None
    forge_latest_version: str | None
    forge_recommended_version: str | None
    forge_api_url: str
    forge_available: bool
    neoforge_game_version: str | None
    neoforge_version: str | None
    neoforge_prerelease_version: str | None
    neoforge_maven_url: str
    neoforge_available: bool
    checked_at: str
    expires_at: str
    sources: tuple[str, ...]
    stale: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _now() -> datetime:
    return datetime.now(UTC)


def _parse_manifest(payload: Any) -> tuple[str, str | None, str | None]:
    if not isinstance(payload, dict):
        raise GameVersionError("Mojang returned an invalid version manifest.")
    latest = payload.get("latest")
    versions = payload.get("versions")
    if not isinstance(latest, dict) or not isinstance(versions, list):
        raise GameVersionError("Mojang's version manifest is missing required fields.")
    release = latest.get("release")
    snapshot = latest.get("snapshot")
    if not isinstance(release, str) or not release or len(release) > 40:
        raise GameVersionError("Mojang's manifest did not contain a valid latest release.")
    if snapshot is not None and (not isinstance(snapshot, str) or len(snapshot) > 40):
        raise GameVersionError("Mojang's manifest contained an invalid snapshot version.")
    release_time = None
    for item in versions:
        if isinstance(item, dict) and item.get("id") == release and item.get("type") == "release":
            candidate = item.get("releaseTime")
            if isinstance(candidate, str) and len(candidate) <= 64:
                release_time = candidate
            break
    return release, snapshot, release_time


def _parse_purpur_build(payload: Any, *, expected_version: str) -> int | None:
    """Return Purpur's latest build only when the response matches the requested game version."""
    if not isinstance(payload, dict) or payload.get("project") != "purpur":
        raise GameVersionError("Purpur returned metadata for an unexpected project.")
    if payload.get("version") != expected_version:
        raise GameVersionError("Purpur returned build metadata for an unexpected Minecraft version.")
    builds = payload.get("builds")
    latest = builds.get("latest") if isinstance(builds, dict) else None
    if isinstance(latest, bool):
        return None
    if isinstance(latest, int) and latest > 0:
        return latest
    if isinstance(latest, str) and latest.isdigit() and int(latest) > 0:
        return int(latest)
    return None


def _parse_fabric_loader(payload: Any) -> str | None:
    """Return the newest stable loader from Fabric's game-version-scoped response."""
    if not isinstance(payload, list):
        raise GameVersionError("Fabric Meta returned an invalid loader list.")
    if not payload:
        return None
    valid_entries = [
        item for item in payload
        if isinstance(item, dict)
        and isinstance(item.get("loader"), dict)
        and isinstance(item.get("intermediary"), dict)
        and isinstance(item["intermediary"].get("version"), str)
    ]
    if not valid_entries:
        raise GameVersionError("Fabric Meta returned invalid loader metadata.")
    for item in valid_entries:
        loader = item["loader"]
        if loader.get("stable") is not True:
            continue
        version = loader.get("version")
        if isinstance(version, str) and version and len(version) <= 80:
            return version
    return None


def _parse_forge_promotions(payload: Any, *, expected_version: str) -> tuple[str | None, str | None]:
    """Return latest/recommended Forge builds mapped to one exact Minecraft version."""
    if not isinstance(payload, dict) or not isinstance(payload.get("promos"), dict):
        raise GameVersionError("Forge returned an invalid promotions document.")
    promos = payload["promos"]

    def read_promotion(kind: str) -> str | None:
        key = f"{expected_version}-{kind}"
        if key not in promos:
            return None
        value = promos[key]
        if (
            not isinstance(value, str)
            or not value
            or len(value) > 80
            or not all(char.isalnum() or char in ".-_+" for char in value)
        ):
            raise GameVersionError("Forge returned an invalid promotion value.")
        return value

    return read_promotion("latest"), read_promotion("recommended")


def _neoforge_version_prefix(expected_version: str) -> str:
    """Map a Minecraft release to NeoForge's documented Maven version prefix."""
    if not isinstance(expected_version, str) or not re.fullmatch(r"\d+(?:\.\d+){1,2}", expected_version):
        raise GameVersionError("Minecraft version is invalid for NeoForge lookup.")
    parts = [int(part) for part in expected_version.split(".")]
    if parts[0] == 1:
        if len(parts) < 3:
            raise GameVersionError("Minecraft version is incomplete for NeoForge lookup.")
        # NeoForge's pre-26 scheme omits Minecraft's leading 1.
        return f"{parts[1]}.{parts[2]}."
    # Since Minecraft 26, NeoForge carries the full three-part game version
    # before its own release counter (for example 26.3.0.119).
    padded = (parts + [0, 0, 0])[:3]
    return ".".join(str(part) for part in padded) + "."


def _parse_neoforge_maven_metadata(
    payload: str | bytes, *, expected_version: str
) -> tuple[str | None, str | None]:
    """Return newest stable and prerelease NeoForge versions for one game release."""
    prefix = _neoforge_version_prefix(expected_version)
    try:
        root = ET.fromstring(payload)
    except (ET.ParseError, TypeError, ValueError) as exc:
        raise GameVersionError("NeoForge returned invalid Maven metadata.") from exc

    versions: list[str] = []
    for element in root.iter():
        if element.tag.rsplit("}", 1)[-1] != "version" or not element.text:
            continue
        candidate = element.text.strip()
        if not candidate.startswith(prefix) or len(candidate) > 100:
            continue
        if re.fullmatch(r"\d+(?:\.\d+){2,3}(?:-[0-9A-Za-z.-]+)?", candidate):
            versions.append(candidate)
    if not versions:
        return None, None

    def version_key(value: str) -> tuple[tuple[int, ...], str]:
        numeric, separator, suffix = value.partition("-")
        return tuple(int(part) for part in numeric.split(".")), suffix if separator else ""

    stable = [value for value in versions if "-" not in value]
    prerelease = [value for value in versions if "-" in value]
    return (
        max(stable, key=version_key) if stable else None,
        max(prerelease, key=version_key) if prerelease else None,
    )


def _parse_paper_builds(payload: Any) -> tuple[int | None, str | None]:
    if not isinstance(payload, list):
        raise GameVersionError("PaperMC returned an invalid stable-build list.")
    for item in payload:
        if not isinstance(item, dict) or item.get("channel") != "STABLE":
            continue
        build = item.get("id")
        if isinstance(build, bool) or not isinstance(build, int) or build < 1:
            continue
        build_time = item.get("time")
        return build, build_time if isinstance(build_time, str) and len(build_time) <= 64 else None
    return None, None


async def _get_json(client: httpx.AsyncClient, url: str) -> Any:
    try:
        async with client.stream("GET", url) as response:
            response.raise_for_status()
            content_type = response.headers.get("content-type", "").lower()
            if "json" not in content_type:
                raise GameVersionError("A version provider returned a non-JSON response.")
            body = bytearray()
            async for chunk in response.aiter_bytes():
                if len(body) + len(chunk) > MAX_RESPONSE_BYTES:
                    raise GameVersionError("A version provider response exceeded the size limit.")
                body.extend(chunk)
    except GameVersionError:
        raise
    except (httpx.HTTPError, OSError) as exc:
        raise GameVersionError("A Minecraft version provider could not be reached.") from exc
    try:
        return json.loads(body)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise GameVersionError("A version provider returned invalid JSON.") from exc


async def _get_xml(client: httpx.AsyncClient, url: str) -> bytes:
    """Fetch a bounded XML response from the fixed NeoForge Maven metadata URL."""
    try:
        async with client.stream("GET", url) as response:
            response.raise_for_status()
            content_type = response.headers.get("content-type", "").lower()
            if "xml" not in content_type:
                raise GameVersionError("NeoForge returned a non-XML metadata response.")
            body = bytearray()
            async for chunk in response.aiter_bytes():
                if len(body) + len(chunk) > MAX_RESPONSE_BYTES:
                    raise GameVersionError("NeoForge metadata exceeded the size limit.")
                body.extend(chunk)
    except GameVersionError:
        raise
    except (httpx.HTTPError, OSError) as exc:
        raise GameVersionError("NeoForge Maven metadata could not be reached.") from exc
    return bytes(body)


def _store_cache(payload: dict[str, Any], *, database_path: str | Path | None = None) -> None:
    path = Path(database_path) if database_path is not None else get_database_path()
    encoded = json.dumps(payload, separators=(",", ":"), ensure_ascii=False)
    with _database(path) as connection:
        connection.execute(
            """CREATE TABLE IF NOT EXISTS upstream_intelligence_cache (
                cache_key TEXT PRIMARY KEY,
                payload_json TEXT NOT NULL,
                checked_at TEXT NOT NULL,
                expires_at TEXT NOT NULL
            )"""
        )
        connection.execute(
            """INSERT INTO upstream_intelligence_cache(cache_key,payload_json,checked_at,expires_at)
               VALUES(?,?,?,?) ON CONFLICT(cache_key) DO UPDATE SET
               payload_json=excluded.payload_json,checked_at=excluded.checked_at,
               expires_at=excluded.expires_at""",
            (CACHE_KEY, encoded, payload["checked_at"], payload["expires_at"]),
        )


def _read_cache(*, database_path: str | Path | None = None) -> dict[str, Any] | None:
    path = Path(database_path) if database_path is not None else get_database_path()
    with _database(path) as connection:
        exists = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='upstream_intelligence_cache'"
        ).fetchone()
        if not exists:
            return None
        row = connection.execute(
            "SELECT payload_json FROM upstream_intelligence_cache WHERE cache_key=?",
            (CACHE_KEY,),
        ).fetchone()
    if row is None:
        return None
    try:
        payload = json.loads(row["payload_json"])
    except (TypeError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


def get_cached_java_release_intelligence(
    *, allow_stale: bool = True, database_path: str | Path | None = None
) -> dict[str, Any] | None:
    payload = _read_cache(database_path=database_path)
    if payload is None:
        return None
    try:
        expires_at = datetime.fromisoformat(str(payload["expires_at"]))
    except (KeyError, TypeError, ValueError):
        return None
    stale = _now() >= expires_at
    if stale and not allow_stale:
        return None
    return payload | {"stale": stale}


def is_java_release_request(message: str) -> bool:
    """Recognise explicit latest/current Minecraft Java release questions."""
    text = " ".join(message.casefold().split())
    if "bedrock" in text:
        return False
    game_mentioned = "minecraft" in text or "java edition" in text
    release_intent = any(term in text for term in (
        "latest version", "current version", "newest version", "latest release",
        "current release", "newest release", "what version is", "which version is",
        "latest minecraft", "newest minecraft", "current minecraft",
        "latest java version", "newest java version", "current java version",
        "current java edition", "latest java edition", "newest java edition",
        "java edition release", "fersiwn ddiweddaraf", "fersiwn presennol",
        "fersiwn newydd", "rhyddhad diweddaraf", "pa fersiwn", "diweddaraf",
    ))
    return game_mentioned and release_intent

async def refresh_java_release_intelligence(
    *, database_path: str | Path | None = None,
    client: httpx.AsyncClient | None = None,
) -> dict[str, Any]:
    """Refresh official Java release metadata and Paper's latest stable build.

    The Paper lookup is deliberately scoped to Mojang's latest stable release;
    no automatic fallback to an older/newer game version or prerelease occurs.
    """
    fresh_cache = get_cached_java_release_intelligence(
        allow_stale=False, database_path=database_path
    )
    if fresh_cache is not None:
        return fresh_cache

    owns_client = client is None
    http = client or httpx.AsyncClient(
        timeout=REQUEST_TIMEOUT,
        trust_env=False,
        follow_redirects=False,
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
    )
    try:
        manifest = await _get_json(http, MOJANG_MANIFEST_URL)
        release, snapshot, release_time = _parse_manifest(manifest)
        # Mojang is authoritative for the game release. Paper is supplementary
        # metadata: its outage must not erase a verified Mojang release.
        paper_version = None
        stable_build = None
        build_time = None
        builds_url = PAPER_PROJECT_URL
        paper_available = False
        paper_sources: tuple[str, ...] = ()
        try:
            paper_payload = await _get_json(http, PAPER_PROJECT_URL)
            project = paper_payload.get("project") if isinstance(paper_payload, dict) else None
            if not isinstance(project, dict) or project.get("id") != "paper":
                raise GameVersionError("PaperMC returned metadata for an unexpected project.")
            builds_url = PAPER_BUILDS_URL.format(version=release)
            builds = await _get_json(http, builds_url)
            stable_build, build_time = _parse_paper_builds(builds)
            paper_version = release
            paper_available = True
            paper_sources = (PAPER_PROJECT_URL, builds_url)
        except GameVersionError:
            # Never fabricate a build or turn a successful Mojang result into
            # a total lookup failure. The summary marks Paper as unavailable.
            pass

        purpur_url = PURPUR_BUILDS_URL.format(version=release)
        purpur_build = None
        purpur_available = False
        purpur_sources: tuple[str, ...] = ()
        try:
            purpur_payload = await _get_json(http, purpur_url)
            purpur_build = _parse_purpur_build(purpur_payload, expected_version=release)
            purpur_available = True
            purpur_sources = (purpur_url,)
        except GameVersionError:
            # Purpur is supplementary: its outage or lack of a matching build
            # must not erase the independently verified Mojang release.
            pass

        fabric_url = FABRIC_LOADER_URL.format(version=quote(release, safe=""))
        fabric_loader = None
        fabric_available = False
        fabric_sources: tuple[str, ...] = ()
        try:
            fabric_payload = await _get_json(http, fabric_url)
            fabric_loader = _parse_fabric_loader(fabric_payload)
            fabric_available = True
            fabric_sources = (fabric_url,)
        except GameVersionError:
            # Fabric is supplementary; an outage cannot invalidate Mojang.
            pass

        forge_latest = None
        forge_recommended = None
        forge_available = False
        forge_sources: tuple[str, ...] = ()
        try:
            forge_payload = await _get_json(http, FORGE_PROMOTIONS_URL)
            forge_latest, forge_recommended = _parse_forge_promotions(
                forge_payload, expected_version=release
            )
            forge_available = True
            forge_sources = (FORGE_PROMOTIONS_URL,)
        except GameVersionError:
            # Forge promotions are supplementary to Mojang's game release.
            pass

        neoforge_version = None
        neoforge_prerelease = None
        neoforge_available = False
        neoforge_sources: tuple[str, ...] = ()
        try:
            neoforge_payload = await _get_xml(http, NEOFORGE_MAVEN_METADATA_URL)
            neoforge_version, neoforge_prerelease = _parse_neoforge_maven_metadata(
                neoforge_payload, expected_version=release
            )
            neoforge_available = True
            neoforge_sources = (NEOFORGE_MAVEN_METADATA_URL,)
        except GameVersionError:
            # NeoForge is supplementary; its outage cannot invalidate Mojang.
            pass

        checked = _now()
        result = ReleaseIntelligence(
            game="Minecraft", edition="Java",
            latest_release=release, latest_snapshot=snapshot,
            release_time=release_time, manifest_url=MOJANG_MANIFEST_URL,
            paper_version=paper_version, paper_stable_build=stable_build,
            paper_build_time=build_time, paper_api_url=builds_url,
            paper_available=paper_available,
            purpur_version=release if purpur_available else None,
            purpur_latest_build=purpur_build,
            purpur_api_url=purpur_url,
            purpur_available=purpur_available,
            fabric_game_version=release if fabric_available else None,
            fabric_loader_version=fabric_loader,
            fabric_api_url=fabric_url,
            fabric_available=fabric_available,
            forge_game_version=release if forge_available else None,
            forge_latest_version=forge_latest,
            forge_recommended_version=forge_recommended,
            forge_api_url=FORGE_PROMOTIONS_URL,
            forge_available=forge_available,
            neoforge_game_version=release if neoforge_available else None,
            neoforge_version=neoforge_version,
            neoforge_prerelease_version=neoforge_prerelease,
            neoforge_maven_url=NEOFORGE_MAVEN_METADATA_URL,
            neoforge_available=neoforge_available,
            checked_at=checked.isoformat(),
            expires_at=(checked + CACHE_TTL).isoformat(),
            sources=(MOJANG_MANIFEST_URL, *paper_sources, *purpur_sources, *fabric_sources, *forge_sources, *neoforge_sources),
        ).to_dict()
        _store_cache(result, database_path=database_path)
        return result
    except Exception:
        cached = get_cached_java_release_intelligence(allow_stale=True, database_path=database_path)
        if cached is not None:
            return cached
        raise
    finally:
        if owns_client:
            await http.aclose()


def format_java_release_summary(data: dict[str, Any], *, language: str = "en") -> str:
    """Render a concise sourced answer without implying an update was installed."""
    release = str(data.get("latest_release") or "unknown")
    snapshot = data.get("latest_snapshot")
    paper_build = data.get("paper_stable_build")
    purpur_build = data.get("purpur_latest_build")
    fabric_loader = data.get("fabric_loader_version")
    forge_latest = data.get("forge_latest_version")
    forge_recommended = data.get("forge_recommended_version")
    neoforge_version = data.get("neoforge_version")
    neoforge_prerelease = data.get("neoforge_prerelease_version")
    stale = bool(data.get("stale"))
    if language == "cy":
        lines = [f"Fersiwn Minecraft Java sefydlog ddiweddaraf: **{release}**."]
        if snapshot:
            lines.append(f"Snapshot diweddaraf (nid fersiwn sefydlog): **{snapshot}**.")
        if not data.get("paper_available", True):
            lines.append("Nid oedd gwybodaeth adeiladu Paper ar gael dros dro; mae fersiwn Minecraft wedi'i gwirio o hyd.")
        elif paper_build is not None:
            lines.append(f"Paper stable ar gyfer {release}: build **{paper_build}**.")
        else:
            lines.append(f"Nid oes build Paper stable wedi'i gadarnhau ar gyfer {release}.")
        if not data.get("purpur_available", False):
            lines.append("Nid oedd gwybodaeth adeiladu Purpur ar gael dros dro; mae fersiwn Minecraft wedi'i gwirio o hyd.")
        elif purpur_build is not None:
            lines.append(f"Purpur ar gyfer {release}: build diweddaraf **{purpur_build}**.")
        else:
            lines.append(f"Nid oes build Purpur wedi'i gadarnhau ar gyfer {release}.")
        if not data.get("fabric_available", False):
            lines.append("Nid oedd gwybodaeth Fabric Loader ar gael dros dro; mae fersiwn Minecraft wedi'i gwirio o hyd.")
        elif fabric_loader:
            lines.append(f"Fabric Loader sefydlog ar gyfer {release}: **{fabric_loader}**.")
        else:
            lines.append(f"Nid oes fersiwn Fabric Loader sefydlog wedi'i chadarnhau ar gyfer {release}.")
        if not data.get("forge_available", False):
            lines.append("Nid oedd gwybodaeth adeiladu Forge ar gael dros dro; mae fersiwn Minecraft wedi'i gwirio o hyd.")
        else:
            if forge_recommended:
                lines.append(f"Forge recommended ar gyfer {release}: **{forge_recommended}**.")
            if forge_latest:
                lines.append(f"Forge latest ar gyfer {release}: **{forge_latest}**.")
            if not forge_recommended and not forge_latest:
                lines.append(f"Nid oes adeilad Forge wedi'i restru ar gyfer {release}.")
        if not data.get("neoforge_available", False):
            lines.append("Nid oedd metadata NeoForge ar gael dros dro; mae fersiwn Minecraft wedi'i gwirio o hyd.")
        else:
            if neoforge_version:
                lines.append(f"NeoForge sefydlog ar gyfer {release}: **{neoforge_version}**.")
            else:
                lines.append(f"Nid oes fersiwn NeoForge sefydlog wedi'i rhestru ar gyfer {release}.")
            if neoforge_prerelease:
                lines.append(f"NeoForge beta/prerelease ar gyfer {release} (nid sefydlog): **{neoforge_prerelease}**.")
        lines.append("Gwybodaeth yn unig — ni chafodd y gweinydd ei ddiweddaru.")
        if stale:
            lines.append("Rhybudd: data wedi'i storio; ni lwyddodd y gwiriad byw.")
        return "\n".join(lines)
    lines = [f"Latest stable Minecraft Java release: **{release}**."]
    if snapshot:
        lines.append(f"Latest snapshot (not a stable release): **{snapshot}**.")
    if not data.get("paper_available", True):
        lines.append("Paper build information is temporarily unavailable; the Minecraft release above was still verified.")
    elif paper_build is not None:
        lines.append(f"Paper stable build for {release}: **{paper_build}**.")
    else:
        lines.append(f"No stable Paper build has been confirmed for {release}.")
    if not data.get("purpur_available", False):
        lines.append("Purpur build information is temporarily unavailable; the Minecraft release above was still verified.")
    elif purpur_build is not None:
        lines.append(f"Purpur latest build for {release}: **{purpur_build}**.")
    else:
        lines.append(f"No Purpur build has been confirmed for {release}.")
    if not data.get("fabric_available", False):
        lines.append("Fabric Loader information is temporarily unavailable; the Minecraft release above was still verified.")
    elif fabric_loader:
        lines.append(f"Latest stable Fabric Loader for {release}: **{fabric_loader}**.")
    else:
        lines.append(f"No stable Fabric Loader version has been confirmed for {release}.")
    if not data.get("forge_available", False):
        lines.append("Forge build information is temporarily unavailable; the Minecraft release above was still verified.")
    else:
        if forge_recommended:
            lines.append(f"Forge recommended build for {release}: **{forge_recommended}**.")
        if forge_latest:
            lines.append(f"Forge latest build for {release}: **{forge_latest}**.")
        if not forge_recommended and not forge_latest:
            lines.append(f"No Forge build is listed for Minecraft {release}.")
    if not data.get("neoforge_available", False):
        lines.append("NeoForge metadata is temporarily unavailable; the Minecraft release above was still verified.")
    else:
        if neoforge_version:
            lines.append(f"Latest stable NeoForge for {release}: **{neoforge_version}**.")
        else:
            lines.append(f"No stable NeoForge version is listed for Minecraft {release}.")
        if neoforge_prerelease:
            lines.append(f"NeoForge prerelease/beta for {release} (not stable): **{neoforge_prerelease}**.")
    lines.append("Information only — no server update has been performed.")
    if stale:
        lines.append("Warning: showing cached data because the live check did not succeed.")
    return "\n".join(lines)
