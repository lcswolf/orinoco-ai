from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from orinoco.game_servers.diagnostic_bundle import DiagnosticBundle, DiagnosticEvidence


NOW = datetime(2026, 12, 30, 12, 0, tzinfo=UTC)


def _evidence(**changes):
    values = {
        "source": "game_panel",
        "outcome": "healthy",
        "observed_at": NOW,
        "confidence": 0.95,
        "completeness": 1.0,
        "summary_code": "server.resources.ok",
        "evidence_ref": "ev_123",
        "age_seconds": 5,
        "collection_duration_ms": 120,
        "truncated": False,
    }
    values.update(changes)
    return DiagnosticEvidence(**values)


def _bundle(**changes):
    values = {
        "correlation_id": "a" * 32,
        "tenant_id": 7,
        "server_identifier": "abc123",
        "window_start": NOW - timedelta(minutes=5),
        "window_end": NOW + timedelta(minutes=5),
        "created_at": NOW,
        "evidence": (_evidence(),),
        "node_reference": "node_01",
    }
    values.update(changes)
    return DiagnosticBundle(**values)


def test_bundle_serialises_only_allowlisted_evidence_metadata():
    payload = _bundle().to_safe_dict()
    assert payload["schema_version"] == 1
    assert payload["correlation_id"] == "a" * 32
    assert payload["tenant_id"] == 7
    assert payload["evidence"][0]["summary_code"] == "server.resources.ok"
    assert "raw_log" not in payload["evidence"][0]
    assert "message" not in payload["evidence"][0]


@pytest.mark.parametrize("source", ["shell", "filesystem", "unknown", None])
def test_evidence_rejects_unregistered_sources(source):
    with pytest.raises(ValueError):
        _evidence(source=source)


@pytest.mark.parametrize("outcome", ["ok", "error", "running", None])
def test_evidence_rejects_unregistered_outcomes(outcome):
    with pytest.raises(ValueError):
        _evidence(outcome=outcome)


@pytest.mark.parametrize("value", [True, -0.1, 1.1, 10**1000, float("nan"), float("inf"), "0.5"])
def test_evidence_rejects_invalid_confidence(value):
    with pytest.raises(ValueError):
        _evidence(confidence=value)


@pytest.mark.parametrize("value", ["Free text with secrets", "../private", "", "A" * 65])
def test_evidence_summary_is_a_code_not_free_text(value):
    with pytest.raises(ValueError):
        _evidence(summary_code=value)


@pytest.mark.parametrize("field,value", [
    ("age_seconds", True),
    ("age_seconds", -1),
    ("age_seconds", 604801),
    ("collection_duration_ms", False),
    ("collection_duration_ms", -1),
    ("collection_duration_ms", 300001),
])
def test_evidence_numeric_metadata_is_bounded(field, value):
    with pytest.raises(ValueError):
        _evidence(**{field: value})


def test_evidence_requires_timezone_aware_timestamp():
    with pytest.raises(ValueError):
        _evidence(observed_at=datetime(2026, 12, 30, 12, 0))


def test_bundle_rejects_invalid_correlation_and_tenant_identity():
    with pytest.raises(ValueError):
        _bundle(correlation_id="not-a-correlation-id")
    with pytest.raises(ValueError):
        _bundle(tenant_id=True)
    with pytest.raises(ValueError):
        _bundle(tenant_id=0)


def test_bundle_rejects_window_over_24_hours_or_reversed():
    with pytest.raises(ValueError):
        _bundle(window_start=NOW - timedelta(days=2))
    with pytest.raises(ValueError):
        _bundle(window_start=NOW + timedelta(minutes=1), window_end=NOW)


def test_bundle_rejects_evidence_outside_window_and_clock_skew():
    with pytest.raises(ValueError):
        _bundle(evidence=(_evidence(observed_at=NOW - timedelta(hours=1)),))


def test_bundle_allows_five_minutes_of_clock_skew():
    bundle = _bundle(evidence=(_evidence(observed_at=NOW - timedelta(minutes=6)),))
    assert len(bundle.to_safe_dict()["evidence"]) == 1


def test_bundle_caps_evidence_count():
    with pytest.raises(ValueError):
        _bundle(evidence=tuple(_evidence() for _ in range(65)))


def test_bundle_rejects_list_instead_of_immutable_evidence_tuple():
    with pytest.raises(ValueError):
        _bundle(evidence=[_evidence()])


def test_bundle_rejects_unknown_schema_version():
    with pytest.raises(ValueError):
        _bundle(schema_version=2)
    with pytest.raises(ValueError):
        _bundle(schema_version=True)
