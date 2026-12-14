"""Tests for the central operational event catalogue and privacy boundary."""
from __future__ import annotations

import json
import logging

import pytest

from orinoco.events import EVENTS, emit_event
from orinoco.logging_config import JsonFormatter, RedactingFilter


def _capture(logger: logging.Logger, event_code: str, **metadata):
    class Capture(logging.Handler):
        record = None

        def emit(self, record):
            self.record = record

    handler = Capture()
    previous_level = logger.level
    logger.setLevel(logging.DEBUG)
    logger.addHandler(handler)
    try:
        emit_event(logger, event_code, **metadata)
        return handler.record
    finally:
        logger.removeHandler(handler)
        logger.setLevel(previous_level)


def test_event_catalogue_has_stable_codes_and_valid_severities():
    assert EVENTS
    assert all("." in code and code == code.lower() for code in EVENTS)
    assert all(
        item.level in {logging.INFO, logging.WARNING, logging.ERROR, logging.CRITICAL}
        for item in EVENTS.values()
    )


def test_emit_event_uses_fixed_message_and_catalogue_severity():
    logger = logging.getLogger("orinoco.events.fixed")
    record = _capture(logger, "performance.high_cpu", cpu_percent=96.5, cpu_count=4, inference_threads=3)
    assert record.levelno == logging.WARNING
    assert record.event_code == "performance.high_cpu"
    assert record.getMessage().startswith(EVENTS["performance.high_cpu"].message)


def test_emit_event_filters_unknown_and_invalid_metadata():
    logger = logging.getLogger("orinoco.events.filter")
    record = _capture(
        logger,
        "llm.request_failed",
        error_code="empty_answer",
        failure_stage="response_validation",
        model="qwen3:4b",
        prompt="PRIVATE_PROMPT",
        http_status=999,
        retry_attempt=True,
        draft_signals=["reasoning_tag", "not_an_allowed_signal"],
    )
    assert record.error_code == "empty_answer"
    assert record.failure_stage == "response_validation"
    assert record.model == "qwen3:4b"
    assert record.draft_signals == ["reasoning_tag"]
    assert not hasattr(record, "prompt")
    assert not hasattr(record, "http_status")
    assert not hasattr(record, "retry_attempt")


def test_emit_event_rejects_unknown_codes():
    with pytest.raises(ValueError, match="Unknown Orinoco event code"):
        emit_event(logging.getLogger("orinoco.events.unknown"), "made.up.event")


def test_startup_diagnostics_are_bounded_and_survive_json_formatting():
    logger = logging.getLogger("orinoco.events.startup")
    record = _capture(
        logger,
        "app.startup",
        app_version="0.1.0-dev",
        build_id="beta.42",
        identity_name="PRIVATE_IDENTITY_NAME",
        prompt="PRIVATE_PROMPT",
    )
    RedactingFilter().filter(record)
    payload = json.loads(JsonFormatter().format(record))
    assert payload["event_code"] == "app.startup"
    assert payload["app_version"] == "0.1.0-dev"
    assert payload["build_id"] == "beta.42"
    assert "identity_name" not in payload
    assert "prompt" not in payload


def test_resource_and_startup_counts_are_exported_with_bounds():
    logger = logging.getLogger("orinoco.events.resources")
    record = _capture(
        logger,
        "resources.detected",
        cpu_count=4,
        inference_threads=3,
        memory_limit_bytes=6 * 1024 * 1024 * 1024,
        settings_count=12,
        identity_version=2,
    )
    payload = json.loads(JsonFormatter().format(record))
    assert payload["cpu_count"] == 4
    assert payload["inference_threads"] == 3
    assert payload["memory_limit_bytes"] == 6 * 1024 * 1024 * 1024
    assert payload["settings_count"] == 12
    assert payload["identity_version"] == 2
