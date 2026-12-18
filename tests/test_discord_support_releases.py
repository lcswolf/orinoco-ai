"""Failure-injection tests for current game release references."""

import asyncio

import pytest

from orinoco.discord.support_releases import build_verified_release_reference


def _kwargs(**overrides):
    values = {
        "is_request": lambda question: True,
        "refresh": None,
        "format_summary": lambda data, language="en": f"release={data['release']}; language={language}",
        "database_path": "test.sqlite3",
        "question": "What is the latest version?",
        "language": "cy",
        "title": "Verified release metadata",
        "source_label": "Sources",
        "source_field": "sources",
        "safety_instruction": "Do not claim an update.",
    }
    values.update(overrides)
    return values


def test_verified_release_reference_uses_checked_provider_data_and_language():
    calls = []

    async def refresh(*, database_path):
        calls.append(database_path)
        return {
            "checked_at": "2026-12-18T12:00:00Z",
            "sources": ["https://official.example/release"],
            "release": "1.2.3",
        }

    result = asyncio.run(build_verified_release_reference(
        **_kwargs(refresh=refresh)
    ))

    assert calls == ["test.sqlite3"]
    assert "checked at 2026-12-18T12:00:00Z" in result
    assert "release=1.2.3; language=cy" in result
    assert "https://official.example/release" in result
    assert "Do not claim an update." in result


def test_rust_release_reference_supports_single_source_and_formatter_without_language():
    calls = []

    async def refresh(*, database_path):
        return {
            "checked_at": "2026-12-18T12:00:00Z",
            "source": "https://rust.facepunch.com/news",
            "release": "December update",
        }

    def formatter(data):
        calls.append(data["release"])
        return "Official announcement summary"

    result = asyncio.run(build_verified_release_reference(
        **_kwargs(
            refresh=refresh,
            format_summary=formatter,
            source_field="source",
            source_label="Source",
            formatter_accepts_language=False,
        )
    ))

    assert calls == ["December update"]
    assert "Official announcement summary" in result
    assert "Source: https://rust.facepunch.com/news" in result


def test_unrelated_question_does_not_refresh_provider():
    async def refresh(**kwargs):
        raise AssertionError("provider must not be called")

    result = asyncio.run(build_verified_release_reference(
        **_kwargs(is_request=lambda question: False, refresh=refresh)
    ))

    assert result is None


def test_provider_failure_propagates_without_creating_a_reference():
    async def refresh(**kwargs):
        raise TimeoutError("upstream private detail")

    with pytest.raises(TimeoutError):
        asyncio.run(build_verified_release_reference(
            **_kwargs(refresh=refresh)
        ))


@pytest.mark.parametrize(
    "record",
    [
        {"sources": ["https://official.example"], "release": "1.2.3"},
        {"checked_at": "2026-12-18T12:00:00Z", "sources": [], "release": "1.2.3"},
        {"checked_at": "2026-12-18T12:00:00Z", "sources": [" "], "release": "1.2.3"},
    ],
)
def test_incomplete_provider_record_fails_closed(record):
    async def refresh(**kwargs):
        return record

    with pytest.raises(ValueError):
        asyncio.run(build_verified_release_reference(
            **_kwargs(refresh=refresh)
        ))


def test_empty_formatted_summary_fails_closed():
    async def refresh(**kwargs):
        return {
            "checked_at": "2026-12-18T12:00:00Z",
            "sources": ["https://official.example"],
            "release": "1.2.3",
        }

    with pytest.raises(ValueError):
        asyncio.run(build_verified_release_reference(
            **_kwargs(refresh=refresh, format_summary=lambda *args, **kwargs: " ")
        ))


def test_java_release_dataclass_is_normalised_through_to_dict():
    class JavaRelease:
        def to_dict(self):
            return {
                "checked_at": "2026-12-18T12:00:00Z",
                "sources": ("https://mojang.example/manifest",),
                "release": "1.21.11",
            }

    async def refresh(**kwargs):
        return JavaRelease()

    result = asyncio.run(build_verified_release_reference(
        **_kwargs(refresh=refresh)
    ))

    assert "release=1.21.11; language=cy" in result
    assert "https://mojang.example/manifest" in result
