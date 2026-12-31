from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from orinoco.db import create_user, initialise_database
from orinoco.game_servers.diagnostic_bundle import DiagnosticBundle, DiagnosticEvidence
from orinoco.game_servers.diagnostic_bundle_store import (
    RETENTION,
    get_diagnostic_bundle,
    list_diagnostic_bundles,
    prune_expired_diagnostic_bundles,
    save_diagnostic_bundle,
)

NOW = datetime(2026, 12, 31, 12, 0, tzinfo=UTC)


def _database(tmp_path):
    path = tmp_path / "orinoco.sqlite3"
    initialise_database(path)
    first = create_user("snapshotowner", "a-long-password-for-snapshots-123", database_path=path)
    second = create_user("snapshotother", "a-long-password-for-snapshots-456", database_path=path)
    return path, first.id, second.id


def _bundle(tenant_id: int, *, correlation: str = "a" * 32, server: str = "server123"):
    evidence = DiagnosticEvidence(
        source="game_panel",
        outcome="warning",
        observed_at=NOW,
        confidence=0.8,
        completeness=0.9,
        summary_code="server.memory.warning",
        evidence_ref="ev_123",
        age_seconds=10,
        collection_duration_ms=250,
        truncated=False,
    )
    return DiagnosticBundle(
        correlation_id=correlation,
        tenant_id=tenant_id,
        server_identifier=server,
        window_start=NOW - timedelta(minutes=5),
        window_end=NOW + timedelta(minutes=5),
        created_at=NOW,
        evidence=(evidence,),
    )


def test_save_and_get_round_trip_only_for_exact_active_tenant(tmp_path):
    path, owner, other = _database(tmp_path)
    bundle = _bundle(owner)
    bundle_id = save_diagnostic_bundle(bundle, now=NOW, database_path=path)

    assert get_diagnostic_bundle(bundle_id, tenant_id=owner, now=NOW, database_path=path) == bundle
    assert get_diagnostic_bundle(bundle_id, tenant_id=other, now=NOW, database_path=path) is None
    assert get_diagnostic_bundle(bundle_id, tenant_id=owner, now=NOW + RETENTION, database_path=path) is None


def test_list_is_limited_to_exact_tenant_and_server_scope(tmp_path):
    path, owner, other = _database(tmp_path)
    first = _bundle(owner, correlation="1" * 32)
    second = _bundle(owner, correlation="2" * 32, server="server456")
    foreign = _bundle(other, correlation="3" * 32)
    save_diagnostic_bundle(first, now=NOW, database_path=path)
    save_diagnostic_bundle(second, now=NOW, database_path=path)
    save_diagnostic_bundle(foreign, now=NOW, database_path=path)

    assert list_diagnostic_bundles(
        tenant_id=owner, server_identifier="server123", now=NOW, database_path=path
    ) == [first]
    assert list_diagnostic_bundles(
        tenant_id=other, server_identifier="server123", now=NOW, database_path=path
    ) == [foreign]


def test_duplicate_incident_scope_is_rejected(tmp_path):
    path, owner, _ = _database(tmp_path)
    save_diagnostic_bundle(_bundle(owner), now=NOW, database_path=path)
    with pytest.raises(ValueError, match="already exists"):
        save_diagnostic_bundle(_bundle(owner), now=NOW, database_path=path)


def test_inactive_tenant_cannot_save_or_read_bundles(tmp_path):
    path, owner, _ = _database(tmp_path)
    bundle_id = save_diagnostic_bundle(_bundle(owner), now=NOW, database_path=path)
    from orinoco.db import _database as connect
    with connect(path) as connection:
        connection.execute("UPDATE users SET active = 0 WHERE id = ?", (owner,))

    with pytest.raises(PermissionError, match="unavailable"):
        save_diagnostic_bundle(_bundle(owner, correlation="b" * 32), now=NOW, database_path=path)
    assert get_diagnostic_bundle(bundle_id, tenant_id=owner, now=NOW, database_path=path) is None
    assert list_diagnostic_bundles(
        tenant_id=owner, server_identifier="server123", now=NOW, database_path=path
    ) == []


def test_prune_removes_only_expired_rows(tmp_path):
    path, owner, _ = _database(tmp_path)
    expired = _bundle(owner)
    fresh = _bundle(owner, correlation="c" * 32)
    expired_id = save_diagnostic_bundle(expired, now=NOW, database_path=path)
    fresh_id = save_diagnostic_bundle(fresh, now=NOW + timedelta(days=1), database_path=path)

    removed = prune_expired_diagnostic_bundles(
        now=NOW + RETENTION, database_path=path
    )
    assert removed == 1
    assert get_diagnostic_bundle(expired_id, tenant_id=owner, now=NOW + RETENTION, database_path=path) is None
    assert get_diagnostic_bundle(fresh_id, tenant_id=owner, now=NOW + RETENTION, database_path=path) == fresh


def test_invalid_scope_and_bounds_are_rejected(tmp_path):
    path, owner, _ = _database(tmp_path)
    with pytest.raises(ValueError, match="tenant"):
        get_diagnostic_bundle("x" * 20, tenant_id=True, now=NOW, database_path=path)
    with pytest.raises(ValueError, match="limit"):
        list_diagnostic_bundles(
            tenant_id=owner, server_identifier="server123", limit=0,
            now=NOW, database_path=path,
        )
