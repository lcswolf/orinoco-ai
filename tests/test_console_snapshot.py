from __future__ import annotations

import pytest

from orinoco.hosting.console_snapshot import consume_console_event, redact_console_text


def test_redacts_credentials_and_personal_identifiers():
    value = "Bearer abc.def ptlc_abcdefgh1234 password=hunter2 admin@example.com 203.0.113.8"
    result = redact_console_text(value)
    assert "abc.def" not in result
    assert "ptlc_abcdefgh1234" not in result
    assert "hunter2" not in result
    assert "admin@example.com" not in result
    assert "203.0.113.8" not in result


def test_accepts_only_documented_receive_events():
    lines = []
    assert consume_console_event({"event": "auth success"}, lines) == "authenticated"
    assert consume_console_event({"event": "status", "args": ["running"]}, lines) == "ignored"
    assert consume_console_event({"event": "stats", "args": ["{}"]}, lines) == "ignored"
    assert consume_console_event({"event": "console output", "args": ["Server ready"]}, lines) == "output"
    assert lines == ["Server ready"]


@pytest.mark.parametrize("event", ["send command", "set state", "arbitrary", "send logs"])
def test_rejects_outbound_or_unknown_events(event):
    with pytest.raises(ValueError):
        consume_console_event({"event": event, "args": ["not allowed"]}, [])


def test_bounds_line_count_and_total_characters():
    lines = ["1234"]
    assert consume_console_event(
        {"event": "console output", "args": ["abcdef"]},
        lines,
        max_lines=2,
        max_chars=7,
    ) == "truncated"
    assert lines == ["1234", "abc"]
    assert consume_console_event(
        {"event": "console output", "args": ["more"]},
        lines,
        max_lines=2,
        max_chars=7,
    ) == "truncated"
    assert len(lines) == 2


def test_bounds_single_event_size():
    lines = []
    result = consume_console_event(
        {"event": "console output", "args": ["x" * 5000]}, lines
    )
    assert result == "truncated"
    assert len(lines[0]) <= 4000


def test_handles_token_lifecycle_without_exposing_token_data():
    assert consume_console_event({"event": "token expiring"}, []) == "token_expiring"
    assert consume_console_event({"event": "token expired"}, []) == "token_expired"


@pytest.mark.parametrize("payload", [None, [], {}, {"event": "console output", "args": "bad"}])
def test_rejects_malformed_events(payload):
    with pytest.raises(ValueError):
        consume_console_event(payload, [])


@pytest.mark.parametrize(
    ("max_lines", "max_chars"),
    [
        (0, 10), (-1, 10), (81, 10), (True, 10),
        (10, 0), (10, -1), (10, 12_001), (10, False),
        (1.5, 10), (10, 1.5),
    ],
)
def test_rejects_invalid_or_expanded_snapshot_budgets(max_lines, max_chars):
    with pytest.raises(ValueError):
        consume_console_event(
            {"event": "console output", "args": ["line"]},
            [],
            max_lines=max_lines,
            max_chars=max_chars,
        )


def test_custom_limits_can_only_tighten_hard_caps():
    lines = []
    assert consume_console_event(
        {"event": "console output", "args": ["x" * 5000]},
        lines,
        max_lines=1,
        max_chars=20,
    ) == "truncated"
    assert lines == ["x" * 20]


def test_multiline_event_cannot_bypass_actual_line_limit():
    lines = []
    payload = {"event": "console output", "args": ["one\ntwo\nthree\nfour"]}
    assert consume_console_event(payload, lines, max_lines=3, max_chars=100) == "truncated"
    assert lines == ["one", "two", "three"]


def test_multiline_event_obeys_total_character_budget():
    lines = []
    payload = {"event": "console output", "args": ["abc\ndefgh\nlast"]}
    assert consume_console_event(payload, lines, max_lines=10, max_chars=6) == "truncated"
    assert lines == ["abc", "def"]
