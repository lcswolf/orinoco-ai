from __future__ import annotations

import json
import logging

import pytest

from orinoco.events import EVENTS, emit_event
from orinoco.logging_config import JsonFormatter, RedactingFilter


def test_event_catalogue_has_stable_codes_and_valid_severities():
    assert EVENTS
    assert all("." in code and code == code.lower() for code in EVENTS)
    assert all(item.level in {logging.INFO, logging.WARNING, logging.ERROR, logging.CRITICAL} for item in EVENTS.values())


def test_emit_event_uses_catalogue_severity_and_fixed_message(caplog):
    logger = logging.getLogger("orinoco.events.test")
    with caplog.at_level(logging.DEBUG, logger="orinoco.events.test"):
        emit_event(logger, "performance.high_cpu", cpu_percent=96.5, cpu_count=4, inference_threads=3)

    record = caplog.records[-1]
    assert record.levelno == logging.WARNING
    assert record.event_code == "performance.high_cpu"
    assert record.getMessage().startswith(EVENTS["performance.high_cpu"].message)


def test_emit_event_drops_unapproved_and_invalid_metadata():
    logger = logging.getLogger("orinoco.events.metadata")
    record = logging.LogRecord("orinoco.events.metadata", logging.ERROR, __file__, 1, "ignored", (), None)
    # Exercise the same allowlist used by emit_event through a captured record.
    class Capture(logging.Handler):
        def emit(self, item):
            self.record = item
    capture = Capture()
    logger.addHandler(capture)
    try:
        emit_event(
            logger,
            "llm.request_failed",
            error_code="empty_answer",
            failure_stage="response_validation",
            model="qwen3:4b",
            prompt="PRIVATE_PROMPT",
            http_status=999,
            retry_attempt=True,
        )
    finally:
        logger.removeHandler(capture)
    assert capture.record.error_code == "empty_answer"
    assert capture.record.failure_stage == "response_validation"
    assert capture.record.model == "qwen3:4b"
    assert not hasattr(capture.record, "prompt")
    assert not hasattr(capture.record, "http_status")
    assert not hasattr(capture.record, "retry_attempt")


def test_emit_event_rejects_unknown_codes():
    with pytest.raises(ValueError, match="Unknown Orinoco event code"):
        emit_event(logging.getLogger("orinoco.events.unknown"), "made.up.event")


def test_event_metadata_survives_json_formatter_without_private_fields():
    logger = logging.getLogger("orinoco.events.format")
    class Capture(logging.Handler):
        def emit(self, item):
            self.record = item
    capture = Capture()
    logger.addHandler(capture)
    try:
        emit_event(logger, "performance.high_cpu", cpu_percent=92.0, cpu_count=2, prompt="private")
    finally:
        logger.removeHandler(capture)
    RedactingFilter().filter(capture.record)
    payload = json.loads(JsonFormatter().format(capture.record))
    assert payload["event_code"] == "performance.high_cpu"
    assert payload["cpu_percent"] == 92.0
    assert "prompt" not in payload
