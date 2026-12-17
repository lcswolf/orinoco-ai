from __future__ import annotations

import pytest

from orinoco.egg_catalogue import EggCatalogueError, get_catalogue_status, validate_catalogue
from orinoco.db import initialise_database


def _entry(**overrides):
    value = {
        "id": 42,
        "name": "Example Minecraft",
        "description": "A test Egg",
        "category": "Games",
        "repo": "https://github.com/pterodactyl/game-eggs",
        "filePath": "minecraft/example/egg.json",
        "downloadUrl": "https://raw.githubusercontent.com/pterodactyl/eggs/main/game_eggs/minecraft/egg.json",
        "lastUpdated": "2026-12-01",
        "hash": "upstream-metadata-only",
        "dockerImages": {"Java 21": "ghcr.io/pterodactyl/yolks:java_21"},
    }
    value.update(overrides)
    return value


def test_catalogue_validation_normalizes_ids_and_metadata():
    result = validate_catalogue([_entry()])
    assert len(result) == 1
    assert result[0]["id"] == "42"
    assert result[0]["name"] == "Example Minecraft"
    assert result[0]["dockerImages"]["Java 21"] == "ghcr.io/pterodactyl/yolks:java_21"


@pytest.mark.parametrize(
    "override",
    [
        {"downloadUrl": "http://raw.githubusercontent.com/owner/repo/egg.json"},
        {"downloadUrl": "https://raw.githubusercontent.com.evil.example/owner/repo/egg.json"},
        {"downloadUrl": "https://127.0.0.1/egg.json"},
        {"filePath": "../private/egg.json"},
        {"repo": "https://github.com.evil.example/owner/repo"},
        {"name": ""},
    ],
)
def test_catalogue_rejects_untrusted_or_malformed_entries(override):
    with pytest.raises(EggCatalogueError):
        validate_catalogue([_entry(**override)])


def test_catalogue_rejects_duplicate_ids():
    with pytest.raises(EggCatalogueError):
        validate_catalogue([_entry(), _entry(name="Duplicate")])


def test_catalogue_rejects_unexpected_feed_shape():
    with pytest.raises(EggCatalogueError):
        validate_catalogue({"eggs": [_entry()]})


def test_catalogue_status_starts_empty_and_persists_store(tmp_path):
    database = tmp_path / "orinoco.sqlite3"
    initialise_database(database)
    status = get_catalogue_status(database_path=database)
    assert status["status"] == "not_checked"
    assert status["entry_count"] == 0
    assert status["entries"] == []



def test_bounded_json_decoder_rejects_deeply_nested_documents():
    from orinoco.egg_catalogue import _decode_json_document

    deeply_nested = b"[" * 1500 + b"]" * 1500
    with pytest.raises(EggCatalogueError, match="invalid JSON"):
        _decode_json_document(deeply_nested, label="Egg definition")


def _egg_definition():
    return {
        "name": "Example Egg",
        "author": "support@example.invalid",
        "description": "Example server definition",
        "startup": "java -jar server.jar",
        "config": {"files": {}, "startup": {}, "logs": {}},
        "scripts": {
            "installation": {
                "script": "echo install",
                "container": "ghcr.io/example/installers:java",
                "entrypoint": "bash",
            }
        },
        "docker_images": {"Java 21": "ghcr.io/example/yolks:java_21"},
    }


def test_egg_definition_validation_accepts_expected_panel_shape():
    from orinoco.egg_catalogue import validate_egg_definition

    result = validate_egg_definition(_egg_definition())
    assert result["name"] == "Example Egg"
    assert result["scripts"]["installation"]["script"] == "echo install"


@pytest.mark.parametrize(
    "mutation",
    [
        {"name": ""},
        {"startup": None},
        {"config": []},
        {"scripts": {}},
        {"scripts": {"installation": {"script": 42}}},
        {"docker_images": []},
    ],
)
def test_egg_definition_validation_rejects_invalid_shapes(mutation):
    from orinoco.egg_catalogue import EggCatalogueError, validate_egg_definition

    definition = _egg_definition()
    definition.update(mutation)
    with pytest.raises(EggCatalogueError):
        validate_egg_definition(definition)


def test_definition_versions_are_retained_and_exported_exactly(tmp_path):
    import hashlib
    import json

    from orinoco.egg_catalogue import (
        _ensure_definition_store,
        export_egg_definition,
        get_egg_definition_review,
    )

    database = tmp_path / "orinoco.sqlite3"
    initialise_database(database)
    _ensure_definition_store(database)
    definition = _egg_definition()
    encoded = json.dumps(definition, sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(encoded.encode()).hexdigest()
    with __import__("sqlite3").connect(database) as connection:
        connection.execute(
            "INSERT INTO egg_definition_versions "
            "(catalogue_id, egg_name, source_url, upstream_hash, sha256, definition_json, fetched_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            ("42", "Example Egg", "https://raw.githubusercontent.com/example/repo/main/egg.json",
             "upstream", digest, encoded, "2026-12-15T00:00:00+00:00"),
        )
    review = get_egg_definition_review("42", database_path=database)
    assert review["status"] == "cached"
    assert review["versions"][0]["sha256"] == digest
    exported, exported_digest = export_egg_definition("42", 1, database_path=database)
    assert exported == definition
    assert exported_digest == digest



def test_egg_definition_accepts_pterodactyl_exported_json_config_strings():
    from orinoco.egg_catalogue import validate_egg_definition

    definition = _egg_definition()
    definition["config"] = {
        "files": "{}",
        "startup": "{\"done\": \"Server started\"}",
        "logs": "{}",
        "stop": "stop",
    }
    assert validate_egg_definition(definition)["config"]["files"] == "{}"


def test_catalogue_download_path_allows_encoded_spaces():
    from urllib.parse import unquote

    entry = _entry(
        filePath="League Sandbox/egg-league-sandbox.json",
        downloadUrl="https://raw.githubusercontent.com/pterodactyl/game-eggs/main/League%20Sandbox/egg-league-sandbox.json",
        repo="https://github.com/pterodactyl/game-eggs",
    )
    normalized = validate_catalogue([entry])[0]
    assert unquote(normalized["downloadUrl"]).endswith(normalized["filePath"])



def test_catalogue_comparison_uses_only_low_confidence_exact_normalised_names():
    from orinoco.egg_catalogue import compare_catalogue_with_installed_eggs

    result = compare_catalogue_with_installed_eggs(
        [
            {"id": "minecraft-paper", "name": "Paper Minecraft", "category": "Games"},
            {"id": "rust", "name": "Rust Dedicated Server", "category": "Games"},
        ],
        [
            {"id": 17, "name": "paper-minecraft", "nest_id": 3, "nest_name": "Minecraft", "updated_at": "2026-12-01"},
            {"id": 18, "name": "Custom Rust", "nest_id": 4, "nest_name": "Other", "updated_at": ""},
        ],
    )
    assert result["comparison_method"] == "normalised_exact_name_only"
    assert result["identity_verified"] is False
    assert result["possible_match_count"] == 1
    assert result["not_found_count"] == 1
    assert result["comparisons"][0]["status"] == "possible_name_match"
    assert result["comparisons"][0]["match_confidence"] == "low"
    assert "not proof" in result["comparisons"][0]["warning"]
    assert result["unmatched_installed_eggs"][0]["panel_egg_id"] == 18


@pytest.mark.parametrize(
    "entry",
    [
        {
            "repo": "https://github.com/pterodactyl/game-eggs",
            "filePath": "League Sandbox/egg-league-sandbox.json",
            "downloadUrl": "https://raw.githubusercontent.com/pterodactyl/game-eggs/main/League%20Sandbox/egg-league-sandbox.json",
        },
        {
            "repo": "https://github.com/pterodactyl/game-eggs",
            "filePath": "minecraft/paper/egg-paper.json",
            "downloadUrl": "https://raw.githubusercontent.com/pterodactyl/game-eggs/main/minecraft/paper/egg-paper.json",
        },
    ],
)
def test_catalogue_download_binding_accepts_exact_upstream_paths(entry):
    from orinoco.egg_catalogue import _validate_catalogue_download_binding

    assert _validate_catalogue_download_binding(entry) == entry["downloadUrl"]


@pytest.mark.parametrize(
    "download_url",
    [
        "https://raw.githubusercontent.com/pterodactyl/game-eggs/main/unexpected/minecraft/paper/egg-paper.json",
        "https://raw.githubusercontent.com/pterodactyl/other-eggs/main/minecraft/paper/egg-paper.json",
        "https://raw.githubusercontent.com/pterodactyl/game-eggs/main/minecraft/other/egg-paper.json",
        "https://raw.githubusercontent.com/pterodactyl/game-eggs/main/minecraft/paper/extra/egg-paper.json",
    ],
)
def test_catalogue_download_binding_rejects_path_mismatch(download_url):
    from orinoco.egg_catalogue import EggCatalogueError, _validate_catalogue_download_binding

    entry = {
        "repo": "https://github.com/pterodactyl/game-eggs",
        "filePath": "minecraft/paper/egg-paper.json",
        "downloadUrl": download_url,
    }
    with pytest.raises(EggCatalogueError):
        _validate_catalogue_download_binding(entry)


def test_egg_definition_rejects_missing_or_invalid_author():
    from orinoco.egg_catalogue import validate_egg_definition

    for author in (None, "", 42, []):
        definition = _egg_definition()
        definition["author"] = author
        with pytest.raises(EggCatalogueError):
            validate_egg_definition(definition)


def test_egg_definition_rejects_oversized_install_script():
    from orinoco.egg_catalogue import validate_egg_definition

    definition = _egg_definition()
    definition["scripts"]["installation"]["script"] = "x" * 500_001
    with pytest.raises(EggCatalogueError):
        validate_egg_definition(definition)

def test_egg_definition_validates_variable_contract_and_rejects_reserved_or_duplicate_names():
    from orinoco.egg_catalogue import validate_egg_definition

    definition = _egg_definition()
    definition["variables"] = [{
        "name": "Game Version",
        "description": "Release to install",
        "env_variable": "GAME_VERSION",
        "default_value": "stable",
        "user_viewable": True,
        "user_editable": True,
        "rules": "required|string|max:32",
        "field_type": "text",
    }]
    assert validate_egg_definition(definition)["variables"][0]["env_variable"] == "GAME_VERSION"

    for names in (["SERVER_PORT"], ["GAME_VERSION", "GAME_VERSION"], ["game_version"]):
        invalid = _egg_definition()
        invalid["variables"] = [
            {"name": "Version", "env_variable": name, "default_value": "1",
             "user_viewable": True, "user_editable": True, "rules": "required"}
            for name in names
        ]
        with pytest.raises(EggCatalogueError):
            validate_egg_definition(invalid)


def test_egg_definition_rejects_missing_installer_container_and_invalid_image_entries():
    from orinoco.egg_catalogue import validate_egg_definition

    missing_container = _egg_definition()
    missing_container["scripts"]["installation"]["container"] = ""
    with pytest.raises(EggCatalogueError):
        validate_egg_definition(missing_container)

    invalid_images = _egg_definition()
    invalid_images["docker_images"] = {"Java": ""}
    with pytest.raises(EggCatalogueError):
        validate_egg_definition(invalid_images)



def test_custom_game_server_definition_is_validated_hashed_and_listed(tmp_path):
    from orinoco.egg_catalogue import create_custom_egg_definition, list_custom_egg_definitions

    database = tmp_path / "custom-definitions.sqlite3"
    initialise_database(database)
    result = create_custom_egg_definition(_egg_definition(), database_path=database)

    assert result["status"] == "draft"
    assert result["id"].startswith("custom-")
    assert len(result["sha256"]) == 64
    assert result["review"]["status"] == "cached"
    assert result["review"]["versions"][0]["source_url"] == "local:administrator-created"

    listed = list_custom_egg_definitions(database_path=database)
    assert len(listed) == 1
    assert listed[0]["id"] == result["id"]
    assert listed[0]["name"] == "Example Egg"
    assert listed[0]["sha256"] == result["sha256"]


def test_custom_game_server_definition_rejects_invalid_or_oversized_content(tmp_path):
    from orinoco.egg_catalogue import EggCatalogueError, create_custom_egg_definition

    database = tmp_path / "invalid-custom-definition.sqlite3"
    initialise_database(database)
    invalid = _egg_definition()
    invalid["author"] = "not-an-email"
    with pytest.raises(EggCatalogueError):
        create_custom_egg_definition(invalid, database_path=database)

    oversized = _egg_definition()
    oversized["description"] = "x" * 10001
    with pytest.raises(EggCatalogueError):
        create_custom_egg_definition(oversized, database_path=database)
