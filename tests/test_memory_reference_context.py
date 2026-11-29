"""Tests for safe, useful memory selection in chat reference context."""

from orinoco.chat.context import select_retrievable_memories


def test_automatic_conversational_filler_is_not_injected_into_context() -> None:
    saved = [
        {"content": "Greeting", "source": "automatic"},
        {"content": "What can I do for you today?", "source": "automatic"},
        {"content": "Hello, I'm Orinoco. I can help with general information and tasks.", "source": "automatic"},
        {"content": "My favourite colour is purple.", "source": "automatic"},
    ]

    assert select_retrievable_memories(saved) == ["My favourite colour is purple."]


def test_manual_memories_are_preserved_and_account_scoped_order_is_kept() -> None:
    saved = [
        {"content": "Hello, I'm Orinoco.", "source": "manual"},
        {"content": "User enjoys hiking.", "source": "automatic"},
    ]

    assert select_retrievable_memories(saved) == [
        "Hello, I'm Orinoco.",
        "User enjoys hiking.",
    ]


def test_memory_selection_is_bounded_and_ignores_empty_values() -> None:
    saved = [
        {"content": " ", "source": "manual"},
        *[{"content": f"Fact {index}", "source": "manual"} for index in range(15)],
    ]

    assert select_retrievable_memories(saved, limit=2) == ["Fact 0", "Fact 1"]
    assert select_retrievable_memories(saved, limit=0) == []


def test_specific_fact_after_filler_prefix_is_preserved() -> None:
    saved = [
        {
            "content": "What can I do for you today? The user is building a Welsh-language assistant.",
            "source": "automatic",
        },
    ]

    assert select_retrievable_memories(saved) == [
        "What can I do for you today? The user is building a Welsh-language assistant.",
    ]
