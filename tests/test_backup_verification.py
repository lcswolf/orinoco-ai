"""Tests for fail-closed fresh Game Panel backup verification."""

import asyncio

import pytest

from orinoco.hosting.backup_verification import (
    BackupVerificationError,
    wait_for_verified_backup,
)

UUID = "12345678-1234-1234-1234-123456789abc"


def _backup(status="completed", successful=True):
    return {
        "uuid": UUID,
        "name": "orinoco-pre-change",
        "created_at": "2027-01-02T12:00:00+00:00",
        "bytes": 123,
        "status": status,
        "is_successful": successful,
        "is_locked": False,
    }


def test_waits_until_exact_backup_is_successfully_completed():
    calls = 0

    async def inventory(*_args):
        nonlocal calls
        calls += 1
        return [_backup("in_progress", False)] if calls == 1 else [_backup()]

    result = asyncio.run(wait_for_verified_backup(
        "https://panel.example.test", "token", "server123", UUID,
        timeout_seconds=2, poll_interval_seconds=0.25, list_backups=inventory,
    ))
    assert result["uuid"] == UUID
    assert result["status"] == "completed"
    assert result["is_successful"] is True
    assert calls == 2


@pytest.mark.parametrize(
    ("records", "message"),
    [
        ([_backup("failed", False)], "backup failed"),
        ([_backup("completed", False)], "did not confirm success"),
        ([], "safety timeout"),
        ([{"uuid": UUID, "status": "unknown"}], "unknown backup state"),
        ([_backup(), _backup()], "duplicate backup records"),
        ([None], "invalid record"),
        ([{"uuid": "bad"}], "invalid identifier"),
    ],
)
def test_unverified_backup_never_passes(records, message):
    async def inventory(*_args):
        return records

    with pytest.raises(BackupVerificationError, match=message):
        asyncio.run(wait_for_verified_backup(
            "https://panel.example.test", "token", "server123", UUID,
            timeout_seconds=1, poll_interval_seconds=0.25, list_backups=inventory,
        ))


def test_rejects_invalid_backup_identifier_before_polling():
    async def inventory(*_args):
        raise AssertionError("must not query provider")

    with pytest.raises(BackupVerificationError, match="identifier is invalid"):
        asyncio.run(wait_for_verified_backup(
            "https://panel.example.test", "token", "server123", "not-a-uuid",
            list_backups=inventory,
        ))


@pytest.mark.parametrize("interval", [float("nan"), float("inf"), float("-inf")])
def test_rejects_non_finite_poll_interval(interval):
    async def inventory(*_args):
        raise AssertionError("must not query provider")

    with pytest.raises(BackupVerificationError, match="timing is invalid"):
        asyncio.run(wait_for_verified_backup(
            "https://panel.example.test", "token", "server123", UUID,
            poll_interval_seconds=interval, list_backups=inventory,
        ))


def test_rejects_unbounded_verification_timeout():
    with pytest.raises(BackupVerificationError, match="timing is invalid"):
        asyncio.run(wait_for_verified_backup(
            "https://panel.example.test", "token", "server123", UUID,
            timeout_seconds=999999,
        ))


def test_create_and_verify_uses_exact_uuid_returned_by_provider():
    from orinoco.hosting.backup_verification import create_and_verify_server_backup

    created_calls = []
    listed_ids = []

    async def create(origin, token, identifier, *, name):
        created_calls.append((origin, identifier, name))
        return _backup("in_progress", False)

    async def inventory(origin, token, identifier):
        listed_ids.append(identifier)
        return [_backup()]

    result = asyncio.run(create_and_verify_server_backup(
        "https://panel.example.test", "token", "server123",
        name="orinoco-pre-change",
        create_backup=create,
        list_backups=inventory,
    ))
    assert created_calls == [
        ("https://panel.example.test", "server123", "orinoco-pre-change")
    ]
    assert listed_ids == ["server123"]
    assert result["uuid"] == UUID
    assert result["is_successful"] is True


@pytest.mark.parametrize("created", [None, [], "not-a-record"])
def test_create_and_verify_rejects_malformed_provider_response(created):
    from orinoco.hosting.backup_verification import create_and_verify_server_backup

    async def create(*_args, **_kwargs):
        return created

    async def inventory(*_args):
        raise AssertionError("must not poll without a provider UUID")

    with pytest.raises(BackupVerificationError, match="invalid new-backup record"):
        asyncio.run(create_and_verify_server_backup(
            "https://panel.example.test", "token", "server123",
            name="orinoco-pre-change",
            create_backup=create,
            list_backups=inventory,
        ))


def test_create_and_verify_rejects_provider_response_without_uuid():
    from orinoco.hosting.backup_verification import create_and_verify_server_backup

    async def create(*_args, **_kwargs):
        return {"status": "completed", "is_successful": True}

    async def inventory(*_args):
        raise AssertionError("must not poll without a provider UUID")

    with pytest.raises(BackupVerificationError, match="did not identify"):
        asyncio.run(create_and_verify_server_backup(
            "https://panel.example.test", "token", "server123",
            name="orinoco-pre-change",
            create_backup=create,
            list_backups=inventory,
        ))
