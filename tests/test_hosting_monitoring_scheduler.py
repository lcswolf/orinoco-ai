"""Durable lease, fairness and adaptive cadence tests for hosting monitoring."""

import sqlite3
from datetime import UTC, datetime, timedelta

import pytest

from orinoco.db import (
    claim_due_hosting_monitoring_subscription,
    acquire_hosting_monitoring_capacity_lease,
    release_hosting_monitoring_capacity_lease,
    set_hosting_monitoring_notifications,
    list_hosting_monitoring_notifications,
    mark_hosting_monitoring_notification_read,
    complete_hosting_monitoring_check,
    create_user,
    disable_hosting_monitoring_subscription,
    enable_hosting_monitoring_subscription,
    get_hosting_monitoring_scheduler_stats,
    hosting_monitoring_lease_is_current,
    initialise_database,
    release_hosting_monitoring_lease,
    save_hosting_client_credential,
    update_hosting_monitoring_provider_state,
)


@pytest.fixture
def monitoring_database(tmp_path):
    database = tmp_path / "monitoring-scheduler.sqlite3"
    initialise_database(database)
    return database


def add_due_subscription(database, username, identifier, *, incident=False):
    user = create_user(username, "a-long-test-password-123", database_path=database)
    save_hosting_client_credential(
        user.id,
        "https://panel.example.test",
        f"encrypted-token-{username}",
        database_path=database,
    )
    enable_hosting_monitoring_subscription(
        user.id,
        identifier,
        f"{username} server",
        interval_seconds=900,
        database_path=database,
    )
    due = (datetime.now(UTC) - timedelta(minutes=2)).isoformat()
    with sqlite3.connect(database) as connection:
        connection.execute(
            """
            UPDATE hosting_monitoring_subscriptions
            SET next_due_at = ?, incident_active = ?
            WHERE user_id = ? AND server_identifier = ?
            """,
            (due, 1 if incident else 0, user.id, identifier),
        )
    return user.id


def test_claim_is_exclusive_until_lease_expires(monitoring_database):
    now = datetime.now(UTC)
    user_id = add_due_subscription(monitoring_database, "leaseowner", "serverlease")

    first = claim_due_hosting_monitoring_subscription(
        now=now, lease_seconds=30, database_path=monitoring_database
    )
    assert first is not None
    assert first["user_id"] == user_id
    assert first["lease_token"]

    assert claim_due_hosting_monitoring_subscription(
        now=now + timedelta(seconds=10), lease_seconds=30,
        database_path=monitoring_database,
    ) is None

    recovered = claim_due_hosting_monitoring_subscription(
        now=now + timedelta(seconds=31), lease_seconds=30,
        database_path=monitoring_database,
    )
    assert recovered is not None
    assert recovered["lease_token"] != first["lease_token"]


def test_customer_fairness_rotates_between_due_accounts(monitoring_database):
    now = datetime.now(UTC)
    first_user = add_due_subscription(monitoring_database, "fairfirst", "serverfirst")
    second_user = add_due_subscription(monitoring_database, "fairsecond", "serversecond")

    first = claim_due_hosting_monitoring_subscription(
        now=now, database_path=monitoring_database
    )
    assert first is not None
    assert release_hosting_monitoring_lease(
        int(first["user_id"]), str(first["server_identifier"]),
        str(first["lease_token"]), database_path=monitoring_database,
    )

    second = claim_due_hosting_monitoring_subscription(
        now=now + timedelta(seconds=1), database_path=monitoring_database
    )
    assert second is not None
    assert int(second["user_id"]) != int(first["user_id"])
    assert {int(first["user_id"]), int(second["user_id"])} == {first_user, second_user}


def test_provider_retry_after_pauses_all_due_jobs(monitoring_database):
    now = datetime.now(UTC)
    add_due_subscription(monitoring_database, "panelbackoff", "serverbackoff")
    retry_at = now + timedelta(seconds=45)
    update_hosting_monitoring_provider_state(
        retry_after_until=retry_at, failed=True, database_path=monitoring_database
    )

    assert claim_due_hosting_monitoring_subscription(
        now=now, database_path=monitoring_database
    ) is None
    user_id = add_due_subscription(monitoring_database, "panelbackoffondemand", "serverbackoff2")
    assert acquire_hosting_monitoring_capacity_lease(
        user_id,
        "serverbackoff2",
        max_concurrency=2,
        now=now,
        database_path=monitoring_database,
    ) is None
    assert claim_due_hosting_monitoring_subscription(
        now=retry_at + timedelta(seconds=1), database_path=monitoring_database
    ) is not None


def test_opt_out_invalidates_current_lease(monitoring_database):
    user_id = add_due_subscription(monitoring_database, "revokedlease", "serverrevoked")
    job = claim_due_hosting_monitoring_subscription(database_path=monitoring_database)
    assert job is not None
    identifier = str(job["server_identifier"])
    token = str(job["lease_token"])

    assert hosting_monitoring_lease_is_current(
        user_id, identifier, token, database_path=monitoring_database
    )
    assert disable_hosting_monitoring_subscription(
        user_id, identifier, database_path=monitoring_database
    )
    assert not hosting_monitoring_lease_is_current(
        user_id, identifier, token, database_path=monitoring_database
    )
    assert not complete_hosting_monitoring_check(
        user_id,
        identifier,
        token,
        observed_state="running",
        success=True,
        next_due_at=datetime.now(UTC) + timedelta(minutes=15),
        database_path=monitoring_database,
    )


def test_completion_records_freshness_and_incident_recovery(monitoring_database):
    user_id = add_due_subscription(monitoring_database, "completionuser", "servercomplete")
    job = claim_due_hosting_monitoring_subscription(database_path=monitoring_database)
    assert job is not None
    now = datetime.now(UTC)

    assert complete_hosting_monitoring_check(
        user_id,
        "servercomplete",
        str(job["lease_token"]),
        observed_state="offline",
        success=True,
        next_due_at=now + timedelta(minutes=10),
        latency_ms=125,
        scheduler_lag_seconds=42,
        effective_interval_seconds=1200,
        database_path=monitoring_database,
    )
    with sqlite3.connect(monitoring_database) as connection:
        row = connection.execute(
            """
            SELECT last_state, failure_count, incident_active, last_latency_ms,
                   scheduler_lag_seconds, effective_interval_seconds, lease_token
            FROM hosting_monitoring_subscriptions
            WHERE user_id = ? AND server_identifier = ?
            """,
            (user_id, "servercomplete"),
        ).fetchone()
    assert row == ("offline", 1, 0, 125, 42, 1200, None)

    # A second offline observation raises the incident priority.
    with sqlite3.connect(monitoring_database) as connection:
        connection.execute(
            "UPDATE hosting_monitoring_subscriptions SET next_due_at = ? WHERE user_id = ?",
            ((now - timedelta(seconds=1)).isoformat(), user_id),
        )
    second = claim_due_hosting_monitoring_subscription(database_path=monitoring_database)
    assert second is not None
    assert complete_hosting_monitoring_check(
        user_id,
        "servercomplete",
        str(second["lease_token"]),
        observed_state="offline",
        success=True,
        next_due_at=now + timedelta(minutes=10),
        database_path=monitoring_database,
    )
    stats = get_hosting_monitoring_scheduler_stats(database_path=monitoring_database)
    assert stats["enabled"] == 1


def test_incident_priority_reserves_capacity_for_routine_customers(monitoring_database):
    now = datetime.now(UTC)
    add_due_subscription(monitoring_database, "incidentfirst", "incidentone", incident=True)
    add_due_subscription(monitoring_database, "incidentsecond", "incidenttwo", incident=True)
    routine_user = add_due_subscription(monitoring_database, "routineuser", "routineone")

    claimed_users = []
    for offset in range(3):
        job = claim_due_hosting_monitoring_subscription(
            now=now + timedelta(seconds=offset), database_path=monitoring_database
        )
        assert job is not None
        claimed_users.append(int(job["user_id"]))
        assert release_hosting_monitoring_lease(
            int(job["user_id"]), str(job["server_identifier"]),
            str(job["lease_token"]), database_path=monitoring_database,
        )

    assert claimed_users[0] != routine_user
    assert claimed_users[1] != routine_user
    assert claimed_users[2] == routine_user


def test_adaptive_cadence_slows_under_pressure_and_recovers_with_hysteresis():
    from orinoco.hosting_monitoring_worker import compute_adaptive_interval

    assert compute_adaptive_interval(
        900, 900, load_ratio=0.2, queue_lag_seconds=0,
        api_latency_ms=100, provider_failures=0, stable_successes=1,
    ) == 900
    assert compute_adaptive_interval(
        900, 900, load_ratio=0.9, queue_lag_seconds=0,
        api_latency_ms=100, provider_failures=0, stable_successes=0,
    ) == 1350
    assert compute_adaptive_interval(
        900, 1350, load_ratio=0.2, queue_lag_seconds=0,
        api_latency_ms=100, provider_failures=0, stable_successes=2,
    ) == 1350
    assert compute_adaptive_interval(
        900, 1350, load_ratio=0.2, queue_lag_seconds=0,
        api_latency_ms=100, provider_failures=0, stable_successes=3,
    ) == 900
    assert compute_adaptive_interval(
        900, 900, load_ratio=2.0, queue_lag_seconds=0,
        api_latency_ms=100, provider_failures=0, stable_successes=0,
    ) == 1800



@pytest.mark.parametrize(
    "load_ratio",
    [True, -0.1, 8.1, 10**1000, float("nan"), float("inf"), float("-inf"), "1.0"],
)
def test_adaptive_interval_rejects_invalid_load_ratios(load_ratio):
    from orinoco.hosting_monitoring_worker import compute_adaptive_interval

    with pytest.raises(ValueError):
        compute_adaptive_interval(
            900, 900, load_ratio=load_ratio, queue_lag_seconds=0,
            api_latency_ms=100, provider_failures=0, stable_successes=0,
        )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("queue_lag_seconds", True),
        ("queue_lag_seconds", -1),
        ("queue_lag_seconds", 604801),
        ("queue_lag_seconds", 1.5),
        ("api_latency_ms", False),
        ("api_latency_ms", -1),
        ("api_latency_ms", 3600001),
        ("api_latency_ms", 1.5),
        ("provider_failures", True),
        ("provider_failures", -1),
        ("provider_failures", 1001),
        ("provider_failures", 1.5),
        ("stable_successes", False),
        ("stable_successes", -1),
        ("stable_successes", 1001),
        ("stable_successes", 1.5),
    ],
)
def test_adaptive_interval_rejects_invalid_scheduler_metrics(field, value):
    from orinoco.hosting_monitoring_worker import compute_adaptive_interval

    metrics = {
        "load_ratio": 0.2,
        "queue_lag_seconds": 0,
        "api_latency_ms": 100,
        "provider_failures": 0,
        "stable_successes": 0,
    }
    metrics[field] = value
    with pytest.raises(ValueError):
        compute_adaptive_interval(900, 900, **metrics)


def test_worker_revalidates_customer_ownership_before_reading_resources(
    monitoring_database, monkeypatch
):
    import asyncio
    import orinoco.hosting_monitoring_worker as worker

    user_id = add_due_subscription(monitoring_database, "workerowned", "serverworker")
    job = claim_due_hosting_monitoring_subscription(database_path=monitoring_database)
    assert job is not None
    credential = {
        "panel_origin": "https://panel.example.test",
        "encrypted_token": "encrypted-worker-token",
    }
    calls = []

    monkeypatch.setattr(worker, "monitoring_enabled", lambda: True)
    monkeypatch.setattr(worker, "get_hosting_client_credential", lambda _user: credential)
    monkeypatch.setattr(worker, "configured_panel_origin", lambda: "https://panel.example.test")
    monkeypatch.setattr(worker, "decrypt_client_token", lambda _token: "decrypted-token")
    monkeypatch.setattr(
        worker,
        "hosting_monitoring_lease_is_current",
        lambda uid, identifier, token: hosting_monitoring_lease_is_current(
            uid, identifier, token, database_path=monitoring_database
        ),
    )

    async def list_servers(_origin, _token):
        calls.append("ownership")
        return [{"identifier": "serverworker"}]

    async def get_resources(_origin, _token, identifier):
        calls.append(("resources", identifier))
        return {"current_state": "running", "resources": {}}

    monkeypatch.setattr(worker, "list_accessible_servers", list_servers)
    monkeypatch.setattr(worker, "get_server_resources", get_resources)
    monkeypatch.setattr(
        worker,
        "get_hosting_monitoring_scheduler_stats",
        lambda: {"maximum_lag_seconds": 0, "provider_consecutive_failures": 0},
    )
    monkeypatch.setattr(worker, "update_hosting_monitoring_provider_state", lambda **_kwargs: None)
    monkeypatch.setattr(
        worker,
        "complete_hosting_monitoring_check",
        lambda uid, identifier, token, **kwargs: complete_hosting_monitoring_check(
            uid, identifier, token, database_path=monitoring_database, **kwargs
        ),
    )

    assert asyncio.run(worker.process_claimed_job(job))
    assert calls == ["ownership", ("resources", "serverworker")]


def test_worker_stops_before_resource_request_when_customer_withdraws_consent(
    monitoring_database, monkeypatch
):
    import asyncio
    import orinoco.hosting_monitoring_worker as worker

    user_id = add_due_subscription(monitoring_database, "workeroptout", "serveroptout")
    job = claim_due_hosting_monitoring_subscription(database_path=monitoring_database)
    assert job is not None
    credential = {
        "panel_origin": "https://panel.example.test",
        "encrypted_token": "encrypted-worker-token",
    }
    resource_calls = []

    monkeypatch.setattr(worker, "monitoring_enabled", lambda: True)
    monkeypatch.setattr(worker, "get_hosting_client_credential", lambda _user: credential)
    monkeypatch.setattr(worker, "configured_panel_origin", lambda: "https://panel.example.test")
    monkeypatch.setattr(worker, "decrypt_client_token", lambda _token: "decrypted-token")
    monkeypatch.setattr(
        worker,
        "hosting_monitoring_lease_is_current",
        lambda uid, identifier, token: hosting_monitoring_lease_is_current(
            uid, identifier, token, database_path=monitoring_database
        ),
    )

    async def list_servers(_origin, _token):
        assert disable_hosting_monitoring_subscription(
            user_id, "serveroptout", database_path=monitoring_database
        )
        return [{"identifier": "serveroptout"}]

    async def get_resources(*_args):
        resource_calls.append("called")
        return {"current_state": "running", "resources": {}}

    monkeypatch.setattr(worker, "list_accessible_servers", list_servers)
    monkeypatch.setattr(worker, "get_server_resources", get_resources)

    assert not asyncio.run(worker.process_claimed_job(job))
    assert resource_calls == []



def test_on_demand_and_scheduled_checks_share_one_global_capacity_budget(monitoring_database):
    now = datetime.now(UTC)
    first_user = add_due_subscription(monitoring_database, "capacityfirst", "capacityone")
    second_user = add_due_subscription(monitoring_database, "capacitysecond", "capacitytwo")

    on_demand = acquire_hosting_monitoring_capacity_lease(
        first_user,
        "capacityone",
        max_concurrency=1,
        now=now,
        database_path=monitoring_database,
    )
    assert on_demand
    assert claim_due_hosting_monitoring_subscription(
        now=now, max_concurrency=1, database_path=monitoring_database
    ) is None
    assert acquire_hosting_monitoring_capacity_lease(
        second_user,
        "capacitytwo",
        max_concurrency=1,
        now=now,
        database_path=monitoring_database,
    ) is None

    assert release_hosting_monitoring_capacity_lease(
        on_demand, database_path=monitoring_database
    )
    scheduled = claim_due_hosting_monitoring_subscription(
        now=now, max_concurrency=1, database_path=monitoring_database
    )
    assert scheduled is not None
    assert acquire_hosting_monitoring_capacity_lease(
        second_user,
        "capacitytwo",
        max_concurrency=1,
        now=now,
        database_path=monitoring_database,
    ) is None

    assert release_hosting_monitoring_lease(
        int(scheduled["user_id"]),
        str(scheduled["server_identifier"]),
        str(scheduled["lease_token"]),
        database_path=monitoring_database,
    )
    replacement = acquire_hosting_monitoring_capacity_lease(
        second_user,
        "capacitytwo",
        max_concurrency=1,
        now=now,
        database_path=monitoring_database,
    )
    assert replacement
    assert release_hosting_monitoring_capacity_lease(
        replacement, database_path=monitoring_database
    )


def test_expired_on_demand_capacity_lease_does_not_block_scheduler(monitoring_database):
    now = datetime.now(UTC)
    user_id = add_due_subscription(monitoring_database, "capacityexpiry", "capacityexpiry")
    token = acquire_hosting_monitoring_capacity_lease(
        user_id,
        "capacityexpiry",
        max_concurrency=1,
        lease_seconds=10,
        now=now,
        database_path=monitoring_database,
    )
    assert token
    job = claim_due_hosting_monitoring_subscription(
        now=now + timedelta(seconds=11),
        max_concurrency=1,
        database_path=monitoring_database,
    )
    assert job is not None



def _record_observation(database, user_id, identifier, state):
    with sqlite3.connect(database) as connection:
        connection.execute(
            "UPDATE hosting_monitoring_subscriptions SET next_due_at = ? WHERE user_id = ? AND server_identifier = ?",
            ((datetime.now(UTC) - timedelta(seconds=1)).isoformat(), user_id, identifier),
        )
    job = claim_due_hosting_monitoring_subscription(database_path=database)
    assert job is not None
    assert int(job["user_id"]) == user_id
    assert complete_hosting_monitoring_check(
        user_id,
        identifier,
        str(job["lease_token"]),
        observed_state=state,
        success=True,
        next_due_at=datetime.now(UTC) + timedelta(minutes=10),
        database_path=database,
    )


def test_private_inbox_alerts_are_off_until_customer_enables_them(monitoring_database):
    user_id = add_due_subscription(monitoring_database, "alertsdefaultoff", "serveralerts")
    _record_observation(monitoring_database, user_id, "serveralerts", "offline")
    _record_observation(monitoring_database, user_id, "serveralerts", "offline")

    assert list_hosting_monitoring_notifications(
        user_id, database_path=monitoring_database
    ) == []


def test_private_inbox_alerts_cover_incident_and_recovery_with_owner_only_read(monitoring_database):
    user_id = add_due_subscription(monitoring_database, "alertsowner", "serveralerts2")
    other_user = create_user("alertsother", "a-long-test-password-123", database_path=monitoring_database).id
    assert set_hosting_monitoring_notifications(
        user_id, "serveralerts2", True, database_path=monitoring_database
    )

    _record_observation(monitoring_database, user_id, "serveralerts2", "offline")
    _record_observation(monitoring_database, user_id, "serveralerts2", "offline")
    incident = list_hosting_monitoring_notifications(
        user_id, database_path=monitoring_database
    )
    assert len(incident) == 1
    assert incident[0]["event_type"] == "incident_started"
    assert "serveralerts2" in str(incident[0]["server_identifier"])

    _record_observation(monitoring_database, user_id, "serveralerts2", "running")
    _record_observation(monitoring_database, user_id, "serveralerts2", "running")
    _record_observation(monitoring_database, user_id, "serveralerts2", "running")
    notifications = list_hosting_monitoring_notifications(
        user_id, database_path=monitoring_database
    )
    assert {item["event_type"] for item in notifications} == {
        "incident_started", "incident_recovered"
    }
    notification_id = int(notifications[0]["notification_id"])
    assert not mark_hosting_monitoring_notification_read(
        other_user, notification_id, database_path=monitoring_database
    )
    assert mark_hosting_monitoring_notification_read(
        user_id, notification_id, database_path=monitoring_database
    )
    updated = list_hosting_monitoring_notifications(
        user_id, database_path=monitoring_database
    )
    assert any(item["notification_id"] == notification_id and item["read_at"] for item in updated)


def test_enabling_alerts_during_an_existing_incident_creates_one_private_alert(monitoring_database):
    user_id = add_due_subscription(monitoring_database, "alertslate", "serveralerts4")
    _record_observation(monitoring_database, user_id, "serveralerts4", "offline")
    _record_observation(monitoring_database, user_id, "serveralerts4", "offline")

    assert set_hosting_monitoring_notifications(
        user_id, "serveralerts4", True, database_path=monitoring_database
    )
    first = list_hosting_monitoring_notifications(user_id, database_path=monitoring_database)
    assert len(first) == 1
    assert first[0]["event_type"] == "incident_active"
    assert set_hosting_monitoring_notifications(
        user_id, "serveralerts4", True, database_path=monitoring_database
    )
    assert len(list_hosting_monitoring_notifications(user_id, database_path=monitoring_database)) == 1
