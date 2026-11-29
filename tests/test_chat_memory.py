"""Tests for safe memory candidate filtering and duplicate detection."""

from orinoco.chat.memory import _is_duplicate_memory, extract_memory_candidates


def test_memory_duplicate_detection_normalises_spelling_and_framing() -> None:
    existing = ["User's favourite colour is purple."]
    assert _is_duplicate_memory("Favorite color is purple", existing)
    assert _is_duplicate_memory("Remembered favorite color is purple", existing)


def test_memory_duplicate_detection_keeps_distinct_facts() -> None:
    existing = ["User's favourite colour is purple."]
    assert not _is_duplicate_memory("User enjoys hiking at weekends", existing)


def test_memory_extraction_rejects_non_json_or_non_list_output() -> None:
    assert extract_memory_candidates("I think the user likes Welsh.") == []
    assert extract_memory_candidates('{"memory": "likes Welsh"}') == []


def test_memory_extraction_keeps_a_clear_non_sensitive_preference() -> None:
    assert extract_memory_candidates('["User likes speaking Welsh."]') == [
        "User likes speaking Welsh."
    ]


def test_memory_duplicate_detection_preserves_more_specific_facts() -> None:
    existing = ["User likes speaking Welsh."]
    assert not _is_duplicate_memory(
        "User likes speaking Welsh and is building a Welsh-language assistant.",
        existing,
    )
