"""Tests for Discord channel-to-conversation continuity and account isolation."""

import hashlib
from datetime import UTC, datetime, timedelta

from orinoco.db import (
    consume_discord_link_code,
    create_conversation,
    create_discord_link_code,
    create_user,
    get_discord_conversation_id,
    initialise_database,
    set_discord_conversation_id,
    unlink_discord_account,
)


def test_discord_conversation_mapping_is_private_and_removed_on_unlink(tmp_path):
    database = tmp_path / "discord-conversations.sqlite3"
    initialise_database(database)
    user = create_user("discordmapuser", "a-long-test-password-123", database_path=database)
    code_hash = hashlib.sha256(b"mapping-code").hexdigest()
    create_discord_link_code(
        user.id,
        code_hash,
        (datetime.now(UTC) + timedelta(minutes=5)).isoformat(),
        database_path=database,
    )
    consume_discord_link_code(code_hash, "123456789012345678", database_path=database)
    conversation_id = create_conversation(
        user.id,
        title="Discord channel",
        database_path=database,
    )
    assert get_discord_conversation_id(
        "123456789012345678", "223456789012345678", "323456789012345678",
        user.id, database_path=database,
    ) is None
    assert set_discord_conversation_id(
        "123456789012345678", "223456789012345678", "323456789012345678",
        conversation_id, user.id, database_path=database,
    ) is True
    assert get_discord_conversation_id(
        "123456789012345678", "223456789012345678", "323456789012345678",
        user.id, database_path=database,
    ) == conversation_id
    assert unlink_discord_account(user.id, database_path=database) is True
    assert get_discord_conversation_id(
        "123456789012345678", "223456789012345678", "323456789012345678",
        user.id, database_path=database,
    ) is None
