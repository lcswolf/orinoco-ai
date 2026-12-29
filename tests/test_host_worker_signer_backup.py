from __future__ import annotations

import os
from pathlib import Path

import pytest

from orinoco_host_worker_signer.backup import BackupError, create_backup, restore_backup
from test_host_worker_isolated_signer import _signer


def test_encrypted_backup_and_staged_restore_preserve_signer_state(tmp_path: Path):
    signer = _signer(tmp_path)
    signer.status()
    backup = tmp_path / "offline-backup" / "signer.enc"
    backup.parent.mkdir(mode=0o700)
    create_backup(signer.state_dir, backup, "a sufficiently long test passphrase")
    assert backup.stat().st_mode & 0o777 == 0o600
    staging = tmp_path / "restore-staging"
    restore_backup(backup, staging, "a sufficiently long test passphrase")
    assert staging.stat().st_mode & 0o777 == 0o700
    for name in ("intermediate-key.pem", "intermediate-cert.pem", "root-cert.pem",
                 "revocations.json", "worker-intermediate.crl.pem"):
        assert (staging / name).is_file()
    assert (staging / "intermediate-key.pem").stat().st_mode & 0o777 == 0o600
    assert (staging / "root-cert.pem").stat().st_mode & 0o777 == 0o644


def test_backup_restore_rejects_wrong_passphrase_and_existing_staging(tmp_path: Path):
    signer = _signer(tmp_path)
    signer.status()
    backup = tmp_path / "signer.enc"
    create_backup(signer.state_dir, backup, "a sufficiently long test passphrase")
    with pytest.raises(BackupError, match="authentication or decryption"):
        restore_backup(backup, tmp_path / "wrong-pass-staging", "a different long passphrase")
    existing = tmp_path / "already-exists"
    existing.mkdir()
    with pytest.raises(BackupError, match="already exists"):
        restore_backup(backup, existing, "a sufficiently long test passphrase")
