"""Failure-injection tests for private Discord support upload registration."""

import pytest

from orinoco.discord.support_uploads import register_support_upload


def _arguments():
    return {
        "discord_user_id": "123456789012345678",
        "linked_user_id": 42,
        "server_name": "Survival",
        "server_identifier": "server-123",
        "original_request": "Why did my server stop?",
    }


def test_upload_registration_passes_exact_verified_context():
    calls = []

    def registrar(**kwargs):
        calls.append(kwargs)

    register_support_upload(register=registrar, **_arguments())
    assert calls == [_arguments()]


def test_upload_registration_propagates_storage_failure_without_retry():
    calls = 0

    def failing_registrar(**kwargs):
        nonlocal calls
        calls += 1
        raise RuntimeError("private storage failure")

    with pytest.raises(RuntimeError):
        register_support_upload(register=failing_registrar, **_arguments())
    assert calls == 1


def test_upload_registration_rejects_missing_identity_before_storage():
    calls = []

    with pytest.raises(ValueError):
        register_support_upload(
            register=lambda **kwargs: calls.append(kwargs),
            **{**_arguments(), "linked_user_id": 0},
        )
    assert calls == []
