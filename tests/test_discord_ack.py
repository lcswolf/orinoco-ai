"""Tests for bounded Discord processing acknowledgement configuration."""

from orinoco.discord.ack import (
    DEFAULT_ERROR_MESSAGE,
    DEFAULT_PROCESSING_MESSAGE,
    DEFAULT_QUEUED_MESSAGE,
    MAX_ACK_TEXT,
    get_ack_settings,
)


def test_discord_ack_settings_use_friendly_defaults():
    settings = get_ack_settings({})
    assert settings.delay_seconds == 2.0
    assert settings.processing_message == DEFAULT_PROCESSING_MESSAGE
    assert settings.queued_message == DEFAULT_QUEUED_MESSAGE
    assert settings.error_message == DEFAULT_ERROR_MESSAGE


def test_discord_ack_settings_allow_admin_copy_and_bounded_delay():
    settings = get_ack_settings(
        {
            "ORINOCO_DISCORD_ACK_DELAY_SECONDS": "3.5",
            "ORINOCO_DISCORD_ACK_MESSAGE": "Working on it",
            "ORINOCO_DISCORD_QUEUED_MESSAGE": "Queued",
            "ORINOCO_DISCORD_ERROR_MESSAGE": "Try again",
        }
    )
    assert settings.delay_seconds == 3.5
    assert settings.processing_message == "Working on it"
    assert settings.queued_message == "Queued"
    assert settings.error_message == "Try again"


def test_discord_ack_settings_reject_invalid_delay_and_blank_copy():
    settings = get_ack_settings(
        {
            "ORINOCO_DISCORD_ACK_DELAY_SECONDS": "not-a-number",
            "ORINOCO_DISCORD_ACK_MESSAGE": "   ",
            "ORINOCO_DISCORD_QUEUED_MESSAGE": "",
            "ORINOCO_DISCORD_ERROR_MESSAGE": "",
        }
    )
    assert settings.delay_seconds == 2.0
    assert settings.processing_message == DEFAULT_PROCESSING_MESSAGE
    assert settings.queued_message == DEFAULT_QUEUED_MESSAGE
    assert settings.error_message == DEFAULT_ERROR_MESSAGE


def test_discord_ack_settings_clamp_out_of_range_delay_and_copy_length():
    settings = get_ack_settings(
        {
            "ORINOCO_DISCORD_ACK_DELAY_SECONDS": "20",
            "ORINOCO_DISCORD_ACK_MESSAGE": "x" * (MAX_ACK_TEXT + 100),
        }
    )
    assert settings.delay_seconds == 2.0
    assert len(settings.processing_message) == MAX_ACK_TEXT
