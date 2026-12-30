from datetime import datetime, timedelta, timezone

import pytest

from orinoco.game_servers.diagnostic_bundle import DiagnosticBundle
from orinoco.investigation.contracts import CheckResult
from orinoco.investigation.coordinator import InvestigationReport, InvestigationStep
from orinoco.investigation.diagnostic_bundle_adapter import bundle_from_investigation


def _report(status="healthy"):
    observed = datetime.now(timezone.utc)
    result = CheckResult(
        status=status,
        observed_at=observed,
        details={"players_online": 4, "private_note": "must not be copied"},
    )
    return InvestigationReport((InvestigationStep("panel_status", 1, result, False),)), observed


def test_investigation_report_converts_to_safe_tenant_scoped_envelope():
    report, observed = _report()
    bundle = bundle_from_investigation(
        report,
        correlation_id="a" * 32,
        tenant_id=42,
        server_identifier="abc123",
        window_start=observed - timedelta(minutes=1),
        window_end=observed + timedelta(minutes=1),
        created_at=observed,
    )

    assert isinstance(bundle, DiagnosticBundle)
    assert bundle.tenant_id == 42
    assert bundle.server_identifier == "abc123"
    assert len(bundle.evidence) == 1
    item = bundle.evidence[0]
    assert item.source == "application"
    assert item.outcome == "healthy"
    assert item.summary_code == "investigation.healthy"
    assert "private_note" not in str(bundle.to_safe_dict())
    assert "players_online" not in str(bundle.to_safe_dict())


@pytest.mark.parametrize(
    ("status", "outcome"),
    [
        ("degraded", "warning"),
        ("unhealthy", "failed"),
        ("unknown", "unavailable"),
        ("unsupported", "not_configured"),
        ("permission_denied", "denied"),
        ("timed_out", "unavailable"),
    ],
)
def test_investigation_statuses_map_to_bounded_outcomes(status, outcome):
    report, observed = _report(status)
    bundle = bundle_from_investigation(
        report,
        correlation_id="b" * 32,
        tenant_id=42,
        server_identifier="abc123",
        window_start=observed - timedelta(minutes=1),
        window_end=observed + timedelta(minutes=1),
        created_at=observed,
    )
    assert bundle.evidence[0].outcome == outcome


def test_empty_or_wrong_report_is_rejected():
    with pytest.raises(ValueError):
        bundle_from_investigation(
            object(),
            correlation_id="c" * 32,
            tenant_id=42,
            server_identifier="abc123",
            window_start=datetime.now(timezone.utc),
            window_end=datetime.now(timezone.utc),
        )
