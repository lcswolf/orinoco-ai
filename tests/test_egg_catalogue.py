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
