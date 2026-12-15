from __future__ import annotations

from datetime import datetime, timezone

import pytest

from orinoco.game_servers.evidence import assess_workload
from orinoco.game_servers.pterodactyl_evidence import evidence_from_pterodactyl_egg


NOW = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)
UUID = "9b2c6d4e-1234-4abc-8def-1234567890ab"


def test_verified_egg_maps_only_uuid_and_name_to_bounded_evidence():
    facts = evidence_from_pterodactyl_egg(
        {
            "uuid": UUID.upper(),
            "name": "Minecraft\x00   Paper",
            "author": "must not be trusted",
            "install_script": "must not be accepted",
            "environment": {"PASSWORD": "secret"},
        },
        observed_at=NOW,
    )

    assert [(fact.kind, fact.value) for fact in facts] == [
        ("egg_uuid", UUID),
        ("egg_name", "Minecraft Paper"),
    ]
    assert all(fact.source == "pterodactyl_egg" for fact in facts)
    assert all(fact.observed_at == NOW for fact in facts)
    assert all(fact.confidence == 0.95 for fact in facts)


def test_single_egg_source_does_not_claim_verified_game_workload():
    facts = evidence_from_pterodactyl_egg(
        {"uuid": UUID, "name": "Minecraft Paper"},
        observed_at=NOW,
    )

    assessment = assess_workload(facts)

    assert assessment.status == "unknown"
    assert assessment.workload == "unknown"
    assert assessment.software is None


def test_missing_egg_is_unknown_without_inventing_evidence():
    assert evidence_from_pterodactyl_egg(None, observed_at=NOW) == ()


@pytest.mark.parametrize(
    "egg",
    [
        {},
        {"uuid": "not-a-uuid", "name": "Minecraft Paper"},
        {"uuid": UUID, "name": ""},
        {"uuid": UUID, "name": "x" * 121},
        {"uuid": UUID, "name": 42},
    ],
)
def test_malformed_egg_metadata_produces_no_evidence(egg):
    assert evidence_from_pterodactyl_egg(egg, observed_at=NOW) == ()


def test_raw_or_non_mapping_panel_payload_is_rejected():
    with pytest.raises(TypeError):
        evidence_from_pterodactyl_egg(
            [{"attributes": {"uuid": UUID, "name": "Minecraft"}}],
            observed_at=NOW,
        )


def test_naive_observation_timestamp_is_rejected():
    with pytest.raises(ValueError, match="timezone-aware"):
        evidence_from_pterodactyl_egg(
            {"uuid": UUID, "name": "Minecraft Paper"},
            observed_at=datetime(2026, 12, 15, 12, 0),
        )
