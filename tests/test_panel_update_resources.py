"""Tests for node resource telemetry validation and threshold evaluation."""
import pytest

from orinoco.panel_updates.resources import (
    ResourceSample, ResourceStatus, ResourceThreshold, evaluate_resources,
)


def by_metric(findings):
    return {finding.metric: finding for finding in findings}


def test_normal_warning_and_critical_thresholds_are_independent():
    findings = by_metric(evaluate_resources(ResourceSample(
        cpu_percent=90, memory_percent=97, disk_percent=50,
    )))
    assert findings["cpu_percent"].status is ResourceStatus.WARNING
    assert findings["memory_percent"].status is ResourceStatus.CRITICAL
    assert findings["disk_percent"].status is ResourceStatus.NORMAL


def test_missing_metrics_are_unknown_not_zero():
    findings = by_metric(evaluate_resources(ResourceSample()))
    assert findings["cpu_percent"].status is ResourceStatus.UNKNOWN
    assert findings["disk_percent"].value is None


def test_load_is_normalised_per_logical_cpu():
    findings = by_metric(evaluate_resources(ResourceSample(load_per_cpu=3.2)))
    assert findings["load_per_cpu"].status is ResourceStatus.CRITICAL


@pytest.mark.parametrize("value", [-0.1, 100.1, float("nan"), float("inf")])
def test_invalid_percentages_are_rejected(value):
    with pytest.raises(ValueError):
        evaluate_resources(ResourceSample(memory_percent=value))


def test_negative_load_is_rejected():
    with pytest.raises(ValueError):
        evaluate_resources(ResourceSample(load_per_cpu=-1))


@pytest.mark.parametrize("field", [
    "network_rx_bytes", "network_tx_bytes", "network_errors", "sampled_at",
])
def test_negative_counters_and_timestamps_are_rejected(field):
    with pytest.raises(ValueError):
        evaluate_resources(ResourceSample(**{field: -1}))


def test_custom_thresholds_can_be_configured():
    findings = by_metric(evaluate_resources(
        ResourceSample(cpu_percent=75),
        {"cpu_percent": ResourceThreshold(70, 90)},
    ))
    assert findings["cpu_percent"].status is ResourceStatus.WARNING


@pytest.mark.parametrize("warning,critical", [(90, 80), (-1, 80), (80, 101)])
def test_invalid_thresholds_are_rejected(warning, critical):
    with pytest.raises(ValueError):
        ResourceThreshold(warning, critical)
