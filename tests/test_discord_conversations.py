"""Tests for Discord channel-to-conversation continuity and account isolation."""

from orinoco.research.presentation import format_research_sources
from orinoco.db import (
    create_conversation,
    initialise_database,
)


def test_discord_research_reply_includes_only_safe_clickable_source_links():
    answer = "The current release information was checked."
    formatted = format_research_sources(answer, [
        {
            "title": "Official release notes",
            "url": "https://example.com/releases",
            "content": "Public release notes.",
            "engine": "SearXNG",
            "published_date": "2026-12-03",
        },
        {
            "title": "Unsafe source",
            "url": "javascript:alert(1)",
            "content": "Not a web source.",
            "engine": "SearXNG",
        },
        {
            "title": "Credential-bearing URL",
            "url": "https://user:password@example.com/releases",
            "content": "Not safe.",
            "engine": "SearXNG",
        },
    ])
    assert formatted.startswith(answer + "\n\nSources:")
    assert "Official release notes (published/updated 2026-12-03): <https://example.com/releases>" in formatted
    assert "javascript:" not in formatted
    assert "user:password" not in formatted
    assert format_research_sources(answer, []) == answer



def test_discord_guest_identity_and_conversation_are_private_per_user(tmp_path):
    from orinoco.db import (
        get_discord_guest_conversation_id,
        get_or_create_discord_guest_user_id,
        create_first_admin,
        list_users,
        set_discord_guest_conversation_id,
    )

    database = tmp_path / "discord-guests.sqlite3"
    initialise_database(database)
    first_id = get_or_create_discord_guest_user_id(
        "123456789012345678", database_path=database
    )
    assert get_or_create_discord_guest_user_id(
        "123456789012345678", database_path=database
    ) == first_id
    second_id = get_or_create_discord_guest_user_id(
        "223456789012345678", database_path=database
    )
    assert second_id != first_id
    assert first_id not in {user.id for user in list_users(database_path=database)}

    # Guest activity must not prevent the first real administrator being created.
    admin = create_first_admin(
        "discordsetupadmin", "a-long-test-password-123", database_path=database
    )
    assert admin.role == "admin"

    conversation_id = create_conversation(
        first_id, title="Public Discord chat", database_path=database
    )
    assert set_discord_guest_conversation_id(
        "123456789012345678", "323456789012345678", "423456789012345678",
        conversation_id, first_id, database_path=database,
    ) is True
    assert get_discord_guest_conversation_id(
        "123456789012345678", "323456789012345678", "423456789012345678",
        first_id, database_path=database,
    ) == conversation_id
    assert get_discord_guest_conversation_id(
        "223456789012345678", "323456789012345678", "423456789012345678",
        second_id, database_path=database,
    ) is None
    assert set_discord_guest_conversation_id(
        "223456789012345678", "323456789012345678", "423456789012345678",
        conversation_id, second_id, database_path=database,
    ) is False
