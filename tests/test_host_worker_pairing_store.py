from __future__ import annotations

import sqlite3
from concurrent.futures import ThreadPoolExecutor

from orinoco_host_worker.pairing_store import PairingStoreError, SQLitePairingStore
from orinoco_host_worker.protocol import create_pairing_token


def test_enrolment_is_bound_to_all_identity_fields_and_single_use(tmp_path):
    token, verifier = create_pairing_token()
    store = SQLitePairingStore(tmp_path / "private" / "pairing.sqlite3")
    store.register_enrolment(
        token_verifier=verifier, worker_id="worker-a", installation_id="install-a",
        tenant_id="tenant-a", host_id="host-a", expires_at=2000,
    )
    assert not store.consume_enrolment(
        token=token, worker_id="worker-a", installation_id="install-a",
        tenant_id="tenant-b", host_id="host-a", now=1000,
    )
    assert store.consume_enrolment(
        token=token, worker_id="worker-a", installation_id="install-a",
        tenant_id="tenant-a", host_id="host-a", now=1000,
    )
    assert not store.consume_enrolment(
        token=token, worker_id="worker-a", installation_id="install-a",
        tenant_id="tenant-a", host_id="host-a", now=1000,
    )


def test_enrolment_rejects_expired_and_unknown_tokens(tmp_path):
    token, verifier = create_pairing_token()
    store = SQLitePairingStore(tmp_path / "pairing.sqlite3")
    store.register_enrolment(
        token_verifier=verifier, worker_id="worker-a", installation_id="install-a",
        tenant_id="tenant-a", host_id="host-a", expires_at=1000,
    )
    assert not store.consume_enrolment(
        token=token, worker_id="worker-a", installation_id="install-a",
        tenant_id="tenant-a", host_id="host-a", now=1000,
    )
    assert not store.consume_enrolment(
        token="wrong", worker_id="worker-a", installation_id="install-a",
        tenant_id="tenant-a", host_id="host-a", now=900,
    )


def test_enrolment_token_can_only_be_consumed_once_under_concurrency(tmp_path):
    token, verifier = create_pairing_token()
    store = SQLitePairingStore(tmp_path / "pairing.sqlite3")
    store.register_enrolment(
        token_verifier=verifier, worker_id="worker-a", installation_id="install-a",
        tenant_id="tenant-a", host_id="host-a", expires_at=2000,
    )

    def consume(_):
        return store.consume_enrolment(
            token=token, worker_id="worker-a", installation_id="install-a",
            tenant_id="tenant-a", host_id="host-a", now=1000,
        )

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(consume, range(16)))
    assert results.count(True) == 1


def test_request_claim_requires_next_sequence_and_unique_request_id(tmp_path):
    store = SQLitePairingStore(tmp_path / "pairing.sqlite3")
    first = "0" * 32
    second = "1" * 32
    assert store.claim_request(worker_id="worker-a", request_id=first, sequence=1, now=1000)
    assert not store.claim_request(worker_id="worker-a", request_id=first, sequence=2, now=1001)
    assert not store.claim_request(worker_id="worker-a", request_id=second, sequence=4, now=1001)
    assert store.claim_request(worker_id="worker-a", request_id=second, sequence=2, now=1002)
    assert not store.claim_request(worker_id="worker-a", request_id="2" * 32, sequence=2, now=1003)


def test_request_sequence_claim_is_atomic_under_concurrency(tmp_path):
    store = SQLitePairingStore(tmp_path / "pairing.sqlite3")

    def claim(index):
        return store.claim_request(
            worker_id="worker-a", request_id=f"{index:032x}", sequence=1, now=1000
        )

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(claim, range(16)))
    assert results.count(True) == 1


def test_store_rejects_symlink_database(tmp_path):
    target = tmp_path / "target.sqlite3"
    target.touch()
    link = tmp_path / "pairing.sqlite3"
    link.symlink_to(target)
    import pytest
    with pytest.raises(PairingStoreError):
        SQLitePairingStore(link)


def test_store_sets_private_database_permissions(tmp_path):
    store = SQLitePairingStore(tmp_path / "pairing.sqlite3")
    store.claim_request(worker_id="worker-a", request_id="a" * 32, sequence=1, now=1000)
    assert (tmp_path / "pairing.sqlite3").stat().st_mode & 0o777 == 0o600
def test_store_rejects_group_or_world_accessible_parent(tmp_path):
    import pytest

    private = tmp_path / "shared"
    private.mkdir(mode=0o755)
    private.chmod(0o755)
    with pytest.raises(PairingStoreError, match="group or other"):
        SQLitePairingStore(private / "pairing.sqlite3")


def test_store_creates_private_parent_directory(tmp_path):
    private = tmp_path / "new-private"
    SQLitePairingStore(private / "pairing.sqlite3")
    assert private.stat().st_mode & 0o777 == 0o700


def test_store_rejects_symlink_parent_directory(tmp_path):
    import pytest

    target = tmp_path / "target"
    target.mkdir(mode=0o700)
    link = tmp_path / "private-link"
    link.symlink_to(target, target_is_directory=True)
    with pytest.raises(PairingStoreError, match="real directory"):
        SQLitePairingStore(link / "pairing.sqlite3")


def test_store_rejects_symlinked_ancestor_directory(tmp_path):
    import pytest

    target = tmp_path / "real-root"
    target.mkdir(mode=0o700)
    link = tmp_path / "root-link"
    link.symlink_to(target, target_is_directory=True)
    with pytest.raises(PairingStoreError, match="real directories"):
        SQLitePairingStore(link / "nested" / "pairing.sqlite3")
def test_register_enrolment_rejects_non_string_verifier(tmp_path):
    import pytest

    store = SQLitePairingStore(tmp_path / "pairing.sqlite3")
    with pytest.raises(ValueError, match="SHA-256"):
        store.register_enrolment(
            token_verifier=None, worker_id="worker-a", installation_id="install-a",
            tenant_id="tenant-a", host_id="host-a", expires_at=2000,
        )
def test_store_rejects_non_ascii_enrolment_identity(tmp_path):
    import pytest

    store = SQLitePairingStore(tmp_path / "pairing.sqlite3")
    token, verifier = create_pairing_token()
    with pytest.raises(ValueError, match="identity"):
        store.register_enrolment(
            token_verifier=verifier, worker_id="worker-☃", installation_id="install-a",
            tenant_id="tenant-a", host_id="host-a", expires_at=2000,
        )


def test_request_claim_rejects_non_ascii_worker_identity(tmp_path):
    store = SQLitePairingStore(tmp_path / "pairing.sqlite3")
    assert not store.claim_request(
        worker_id="worker-☃", request_id="a" * 32, sequence=1, now=1000
    )


def test_enrolment_consumption_rejects_malformed_identity_and_token(tmp_path):
    store = SQLitePairingStore(tmp_path / "pairing.sqlite3")
    token, verifier = create_pairing_token()
    store.register_enrolment(
        token_verifier=verifier, worker_id="worker-a", installation_id="install-a",
        tenant_id="tenant-a", host_id="host-a", expires_at=2000,
    )
    assert not store.consume_enrolment(
        token=token, worker_id="worker-☃", installation_id="install-a",
        tenant_id="tenant-a", host_id="host-a", now=1000,
    )
    assert not store.consume_enrolment(
        token=token, worker_id="worker-a", installation_id=None,
        tenant_id="tenant-a", host_id="host-a", now=1000,
    )
    assert not store.consume_enrolment(
        token="bad-\ud800-token", worker_id="worker-a", installation_id="install-a",
        tenant_id="tenant-a", host_id="host-a", now=1000,
    )
