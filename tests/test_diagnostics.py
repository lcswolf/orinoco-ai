from __future__ import annotations

import json
import sqlite3
import zipfile

import anyio
import pytest

from orinoco import diagnostics
from orinoco.runtime_settings import reset_runtime_settings


def test_database_check_uses_read_only_connection_and_reports_schema(tmp_path, monkeypatch):
    path = tmp_path / "orinoco.sqlite3"
    connection = sqlite3.connect(path)
    connection.execute("PRAGMA user_version = 17")
    connection.close()
    monkeypatch.setattr(diagnostics, "get_database_path", lambda: path)

    result = diagnostics.check_database()

    assert result["status"] == "pass"
    assert result["schema_version"] == 17


def test_database_check_reports_missing_database_without_creating_it(tmp_path, monkeypatch):
    path = tmp_path / "missing.sqlite3"
    monkeypatch.setattr(diagnostics, "get_database_path", lambda: path)

    result = diagnostics.check_database()

    assert result["status"] == "fail"
    assert not path.exists()


def test_storage_checks_do_not_create_missing_directories(tmp_path, monkeypatch):
    root = tmp_path / "data"
    monkeypatch.setattr(diagnostics, "get_database_path", lambda: root / "orinoco.sqlite3")

    results = diagnostics.check_storage()

    assert results
    assert not root.exists()
    assert all(item["status"] in {"pass", "warning", "fail"} for item in results)


def test_ollama_check_reports_missing_model_without_downloading(monkeypatch):
    class Response:
        def raise_for_status(self):
            return None

        def json(self):
            return {"models": [{"name": "other:1b"}]}

    class Client:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def get(self, url):
            assert url.endswith("/api/tags")
            return Response()

    monkeypatch.setattr(diagnostics.httpx, "AsyncClient", Client)
    result = anyio.run(diagnostics.check_ollama, "wanted:1b")

    assert result["status"] == "warning"
    assert result["selected_model"] == "wanted:1b"


def test_ollama_check_reports_unavailable_service(monkeypatch):
    class Client:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def get(self, url):
            raise diagnostics.httpx.ConnectError("not available")

    monkeypatch.setattr(diagnostics.httpx, "AsyncClient", Client)
    result = anyio.run(diagnostics.check_ollama)

    assert result["status"] == "fail"
    assert "could not be reached" in result["summary"]


def test_cpu_load_percent_is_relative_to_allocated_cpu_count(monkeypatch):
    monkeypatch.setattr(diagnostics.os, "getloadavg", lambda: (1.0, 0.8, 0.6))
    assert diagnostics._cpu_load_percent(4) == 25.0
    assert diagnostics._cpu_load_percent(1) == 100.0
    assert diagnostics._cpu_load_percent(0) is None


def test_cpu_load_percent_handles_unavailable_load_average(monkeypatch):
    def unavailable():
        raise OSError("not available")

    monkeypatch.setattr(diagnostics.os, "getloadavg", unavailable)
    assert diagnostics._cpu_load_percent(4) is None


def test_run_diagnostics_combines_results(monkeypatch):
    monkeypatch.setattr(diagnostics, "check_database", lambda: {"name": "database", "status": "pass", "summary": "ok"})
    monkeypatch.setattr(diagnostics, "check_storage", lambda: [])
    async def ollama():
        return {"name": "ollama", "status": "warning", "summary": "missing model"}
    monkeypatch.setattr(diagnostics, "check_ollama", ollama)

    result = anyio.run(diagnostics.run_diagnostics)

    assert result["status"] == "warning"
    assert [item["name"] for item in result["checks"]] == ["database", "ollama", "backup_scheduler"]
    assert result["resources"]["cpu_count"] >= 1
    assert result["resources"]["ai_threads"] >= 1




def test_backup_scheduler_diagnostics_exports_only_safe_status(tmp_path, monkeypatch):
    reset_runtime_settings()
    backup_root = tmp_path / "backups"
    backup_root.mkdir()
    monkeypatch.setenv("ORINOCO_BACKUP_ENABLED", "true")
    monkeypatch.setenv("ORINOCO_BACKUP_PATH", str(backup_root))
    (backup_root / ".scheduler-status.json").write_text(json.dumps({
        "last_attempt_at": "2026-12-11T03:00:00+00:00",
        "last_success_at": "2026-12-11T03:01:00+00:00",
        "last_error": "BackupError: PRIVATE_REMOTE_RESPONSE password=do-not-export",
        "last_upload": {"bucket": "private-bucket", "key": "private/object", "verified": False},
        "last_pruned_count": 3,
        "last_backup": "orinoco-20261211T030000Z.oribak",
    }), encoding="utf-8")

    result = diagnostics.check_backup_scheduler()
    exported = json.dumps(result)

    assert result["name"] == "backup_scheduler"
    assert result["status"] == "warning"
    assert result["state"] == "failed"
    assert result["last_error_type"] == "BackupError"
    assert result["last_pruned_count"] == 3
    assert result["remote_upload_verified"] is False
    assert "PRIVATE_REMOTE_RESPONSE" not in exported
    assert "private-bucket" not in exported
    assert "private/object" not in exported
    assert "do-not-export" not in exported


def test_backup_scheduler_diagnostics_marks_disabled_and_missing_state(tmp_path, monkeypatch):
    reset_runtime_settings()
    monkeypatch.setenv("ORINOCO_BACKUP_ENABLED", "false")
    monkeypatch.setenv("ORINOCO_BACKUP_PATH", str(tmp_path / "backups"))

    disabled = diagnostics.check_backup_scheduler()
    assert disabled["status"] == "skipped"
    assert disabled["state"] == "disabled"

    monkeypatch.setenv("ORINOCO_BACKUP_ENABLED", "true")
    reset_runtime_settings()  # Runtime settings are intentionally a process-start snapshot.
    missing = diagnostics.check_backup_scheduler()
    assert missing["status"] == "warning"
    assert missing["state"] == "unknown"


def test_backup_scheduler_diagnostics_refuses_symlink_status(tmp_path, monkeypatch):
    reset_runtime_settings()
    backup_root = tmp_path / "backups"
    backup_root.mkdir()
    outside = tmp_path / "outside.json"
    outside.write_text(json.dumps({"last_success_at": "2026-12-11T03:00:00+00:00"}), encoding="utf-8")
    (backup_root / ".scheduler-status.json").symlink_to(outside)
    monkeypatch.setenv("ORINOCO_BACKUP_ENABLED", "true")
    monkeypatch.setenv("ORINOCO_BACKUP_PATH", str(backup_root))

    result = diagnostics.check_backup_scheduler()

    assert result["status"] == "warning"
    assert result["state"] == "unknown"



def test_support_bundle_excludes_free_form_log_messages_and_is_a_valid_zip(tmp_path, monkeypatch):
    database = tmp_path / "data" / "orinoco.sqlite3"
    log_dir = database.parent / "logs"
    log_dir.mkdir(parents=True)
    (log_dir / "orinoco.log").write_text(
        json.dumps({
            "timestamp": "2026-11-26T12:00:00+00:00",
            "level": "ERROR",
            "logger": "orinoco.test",
            "event_code": "test.failure",
            "request_id": "0123456789abcdef0123456789abcdef",
            "message": "PRIVATE_CHAT_MESSAGE_DO_NOT_EXPORT",
            "exception": "password=super-secret",
        }) + "\n",
        encoding="utf-8",
    )
    (log_dir / "discord-worker.log").write_text(
        json.dumps({
            "timestamp": "2026-11-26T12:01:00+00:00",
            "level": "WARNING",
            "logger": "orinoco.hosting.power_actions",
            "event_code": "hosting.power_permission_denied",
            "required_permission": "control.restart",
            "owner_flag_value": True,
            "permission_meta_present": True,
            "owner_flag_present": True,
            "user_permissions_present": False,
            "user_permissions_is_list": False,
            "user_permissions_count": 0,
            "granted_permissions": ["control.start", "control.restart", "control.kill"],
            "message": "PRIVATE_DISCORD_CONTENT",
        }) + "\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(diagnostics, "get_database_path", lambda: database)

    async def fake_report():
        return {"status": "pass", "version": "test", "checks": []}

    monkeypatch.setattr(diagnostics, "run_diagnostics", fake_report)
    bundle = anyio.run(diagnostics.build_support_bundle)

    archive_path = tmp_path / "support.zip"
    archive_path.write_bytes(bundle)
    with zipfile.ZipFile(archive_path) as archive:
        assert set(archive.namelist()) == {
            "diagnostics.json", "logs/recent-events.jsonl", "logs/discord-worker-events.jsonl",
            "logs/recent-console.log", "manifest.json"
        }
        exported = "\n".join(archive.read(name).decode("utf-8") for name in archive.namelist())
        assert "test.failure" in exported
        discord_events = archive.read("logs/discord-worker-events.jsonl").decode("utf-8")
        assert "hosting.power_permission_denied" in discord_events
        assert '"owner_flag_value":true' in discord_events
        assert "PRIVATE_DISCORD_CONTENT" not in exported
        console_log = archive.read("logs/recent-console.log").decode("utf-8")
        assert "hosting.power_permission_denied" in console_log
        assert "Orinoco application console log (redacted)" in console_log
        assert "test.failure" in console_log
        assert "PRIVATE_CHAT_MESSAGE_DO_NOT_EXPORT" not in console_log
        assert "PRIVATE_CHAT_MESSAGE_DO_NOT_EXPORT" not in exported
        assert "super-secret" not in exported
        assert "exception" not in archive.read("logs/recent-events.jsonl").decode("utf-8")



def test_support_bundle_restricts_all_exported_log_metadata(tmp_path):
    log_dir = tmp_path / "logs"
    log_dir.mkdir()
    log_file = log_dir / "orinoco.log"
    log_file.write_text(
        json.dumps({
            "event_code": "valid.event",
            "level": "ERROR",
            "logger": "orinoco.test",
            "request_id": "0123456789abcdef0123456789abcdef",
            "timestamp": "2026-11-26T12:00:00+00:00",
            "message": "must never be copied",
        }) + "\n" + json.dumps({
            "event_code": "bad\nevent",
            "level": "ERROR\nINJECTED",
            "logger": "attacker\nforged",
            "request_id": "password=supersecret",
            "timestamp": "2026-11-26T12:00:00\nforged",
        }) + "\n",
        encoding="utf-8",
    )

    exported, _ = diagnostics._safe_recent_log_events(log_file)
    records = [json.loads(line) for line in exported.splitlines()]

    assert records == [{
        "event_code": "valid.event",
        "level": "ERROR",
        "logger": "orinoco.test",
        "request_id": "0123456789abcdef0123456789abcdef",
        "timestamp": "2026-11-26T12:00:00+00:00",
    }]
    assert "must never be copied" not in exported
    assert "forged" not in exported


def test_support_log_export_refuses_symlink_file_and_directory(tmp_path):
    real_dir = tmp_path / "real"
    real_dir.mkdir()
    real_log = real_dir / "orinoco.log"
    real_log.write_text(json.dumps({"event_code": "safe.event"}) + "\n", encoding="utf-8")

    linked_file = real_dir / "linked.log"
    linked_file.symlink_to(real_log)
    assert diagnostics._safe_recent_log_events(linked_file) == ("", False)

    linked_dir = tmp_path / "linked-dir"
    linked_dir.symlink_to(real_dir, target_is_directory=True)
    assert diagnostics._safe_recent_log_events(linked_dir / "orinoco.log") == ("", False)


def test_support_log_export_rejects_unbounded_limits(tmp_path):
    log_file = tmp_path / "orinoco.log"
    log_file.write_text("", encoding="utf-8")

    with pytest.raises(ValueError):
        diagnostics._safe_recent_log_events(log_file, limit_bytes=2 * 1024 * 1024)



def test_diagnostics_exports_only_validated_runtime_and_configuration(monkeypatch):
    reset_runtime_settings()
    monkeypatch.setenv("ORINOCO_COMMIT", "deadbeef1234567")
    monkeypatch.setenv("AI_MODEL", "qwen2.5:0.5b")
    monkeypatch.setenv("MODEL_CONTEXT", "1024")
    monkeypatch.setenv("TIMEZONE", "Europe/London")
    monkeypatch.setenv("AUTO_DOWNLOAD_MODEL", "false")
    monkeypatch.setenv("AUTO_SAVE_MEMORIES", "false")
    monkeypatch.setenv("ENABLE_WEB_SEARCH", "true")
    monkeypatch.setenv("ORINOCO_BACKUP_ENABLED", "false")

    runtime = diagnostics._safe_runtime_metadata()
    configuration = diagnostics._safe_configuration_summary()

    assert runtime["commit"] == "deadbeef1234567"
    assert runtime["python_version"]
    assert runtime["platform"]
    assert runtime["architecture"]
    assert configuration == {
        "selected_model": "qwen2.5:0.5b",
        "model_context": 4096,
        "timezone": "Europe/London",
        "auto_download_model": False,
        "auto_save_memories": False,
        "web_search_enabled": True,
        "discord_enabled": False,
        "hosting_support_enabled": False,
        "game_server_status_enabled": False,
        "cpu_mode": "auto",
        "automatic_backups_enabled": False,
    }


def test_diagnostics_omits_malformed_or_secret_like_environment_values(monkeypatch):
    reset_runtime_settings()
    monkeypatch.setenv("ORINOCO_COMMIT", "token=super-secret")
    monkeypatch.setenv("AI_MODEL", "password=super-secret")
    monkeypatch.setenv("MODEL_CONTEXT", "999999999")
    monkeypatch.setenv("TIMEZONE", "secret value")
    monkeypatch.setenv("AUTO_DOWNLOAD_MODEL", "perhaps")
    monkeypatch.setenv("AUTO_SAVE_MEMORIES", "false")
    monkeypatch.setenv("ENABLE_WEB_SEARCH", "true")
    monkeypatch.setenv("ORINOCO_BACKUP_ENABLED", "false")

    report = {
        "runtime": diagnostics._safe_runtime_metadata(),
        "configuration": diagnostics._safe_configuration_summary(),
    }
    exported = json.dumps(report)

    assert report["runtime"]["commit"] is None
    assert report["configuration"]["selected_model"] == "qwen3:4b-instruct"
    assert report["configuration"]["model_context"] == 4096
    assert report["configuration"]["timezone"] == "Europe/London"
    assert report["configuration"]["auto_download_model"] is None
    assert "super-secret" not in exported
    assert "password=" not in exported
    assert "token=" not in exported


def test_diagnostics_context_parser_bounds_oversized_values(monkeypatch):
    reset_runtime_settings()
    monkeypatch.setenv("MODEL_CONTEXT", "9" * 5000)

    summary = diagnostics._safe_configuration_summary()

    assert summary["model_context"] == 4096


def test_recent_performance_is_bounded_and_contains_no_prompt_content():
    from orinoco import performance

    performance.clear_for_tests()
    for index in range(25):
        performance.record_generation({
            "timestamp": f"2026-11-29T20:00:{index:02d}+00:00",
            "model": "qwen2.5:1.5b",
            "prompt_tokens": 100 + index,
            "reply_tokens": 20,
            "tokens_per_second": 25.0,
            "wall_time_ms": 900.0,
            "prompt": "PRIVATE_PROMPT_MUST_NOT_BE_STORED",
            "reply": "PRIVATE_REPLY_MUST_NOT_BE_STORED",
        })

    report = performance.recent_performance()
    exported = json.dumps(report)
    assert report["sample_count"] == 20
    assert report["average_tokens_per_second"] == 25.0
    assert report["average_reply_ms"] == 900.0
    assert "PRIVATE_PROMPT" not in exported
    assert "PRIVATE_REPLY" not in exported
    assert report["recent"][0]["prompt_tokens"] == 105
    performance.clear_for_tests()


def test_recent_performance_retains_bounded_cpu_metrics():
    from orinoco import performance

    performance.clear_for_tests()
    performance.record_generation({
        "timestamp": "2026-12-01T10:00:00+00:00",
        "cpu_percent": 96.2,
        "inference_threads": 3,
        "cpu_count": 4,
    })
    recent = performance.recent_performance()["recent"][0]
    assert recent["cpu_percent"] == 96.2
    assert recent["inference_threads"] == 3
    assert recent["cpu_count"] == 4
    performance.clear_for_tests()


def test_performance_ignores_invalid_measurements():
    from orinoco import performance

    performance.clear_for_tests()
    performance.record_generation({"timestamp": "2026-11-29T20:00:00+00:00", "tokens_per_second": -5, "reply_tokens": True})
    report = performance.recent_performance()
    assert report["sample_count"] == 1
    assert "tokens_per_second" not in report["recent"][0]
    assert "reply_tokens" not in report["recent"][0]
    performance.clear_for_tests()


def test_error_log_exports_metadata_only_from_rotated_logs(tmp_path, monkeypatch):
    database = tmp_path / "data" / "orinoco.sqlite3"
    log_dir = database.parent / "logs"
    log_dir.mkdir(parents=True)
    (log_dir / "orinoco.log.1").write_text(json.dumps({
        "timestamp": "2026-12-01T10:00:00+00:00",
        "level": "ERROR",
        "logger": "orinoco.worker",
        "event_code": "worker.failed",
        "request_id": "0123456789abcdef0123456789abcdef",
        "message": "Worker failed with private chat content",
        "exception": "Traceback\nRuntimeError: private-value",
    }) + "\n", encoding="utf-8")
    (log_dir / "orinoco.log").write_text(json.dumps({
        "timestamp": "2026-12-01T10:01:00+00:00",
        "level": "INFO",
        "logger": "orinoco.worker",
        "event_code": "worker.started",
        "message": "Started",
    }) + "\n", encoding="utf-8")
    monkeypatch.setattr(diagnostics, "get_database_path", lambda: database)

    exported = diagnostics.build_error_log()

    assert "worker.failed" in exported
    assert "ERROR" in exported
    assert "orinoco.worker" in exported
    assert "0123456789abcdef0123456789abcdef" in exported
    assert "worker.started" not in exported
    assert "private chat content" not in exported
    assert "private-value" not in exported
    assert "Traceback" not in exported
    assert "Message:" not in exported


def test_error_log_includes_validated_high_cpu_details_without_free_form_data(tmp_path, monkeypatch):
    database = tmp_path / "data" / "orinoco.sqlite3"
    log_dir = database.parent / "logs"
    log_dir.mkdir(parents=True)
    (log_dir / "orinoco.log").write_text(json.dumps({
        "timestamp": "2026-12-01T10:00:00+00:00",
        "level": "WARNING",
        "logger": "orinoco.llm.ollama",
        "event_code": "performance.high_cpu",
        "request_id": "0123456789abcdef0123456789abcdef",
        "cpu_percent": 96.2,
        "cpu_count": 4,
        "inference_threads": 3,
        "message": "PRIVATE_CHAT_MUST_NOT_EXPORT",
    }) + "\n", encoding="utf-8")
    monkeypatch.setattr(diagnostics, "get_database_path", lambda: database)

    exported = diagnostics.build_error_log()

    assert "performance.high_cpu" in exported
    assert "CPU pressure: 96.2% of 4 allocated CPUs; inference threads: 3." in exported
    assert "PRIVATE_CHAT_MUST_NOT_EXPORT" not in exported


def test_error_log_ignores_unstructured_records_and_refuses_symlinks(tmp_path, monkeypatch):
    database = tmp_path / "data" / "orinoco.sqlite3"
    log_dir = database.parent / "logs"
    log_dir.mkdir(parents=True)
    outside = tmp_path / "outside.log"
    outside.write_text(json.dumps({
        "level": "ERROR", "logger": "orinoco.test", "event_code": "safe.event",
        "message": "must-not-be-read",
    }) + "\n", encoding="utf-8")
    (log_dir / "orinoco.log").symlink_to(outside)
    monkeypatch.setattr(diagnostics, "get_database_path", lambda: database)

    exported = diagnostics.build_error_log()

    assert "must-not-be-read" not in exported
    assert "No recent warning or error event metadata" in exported


def test_error_log_rejects_oversized_records_and_bounds_export(tmp_path, monkeypatch):
    database = tmp_path / "data" / "orinoco.sqlite3"
    log_dir = database.parent / "logs"
    log_dir.mkdir(parents=True)
    record = {
        "timestamp": "2026-12-01T10:00:00+00:00", "level": "ERROR",
        "logger": "orinoco.test", "event_code": "test.large",
        "message": "x" * 2000, "exception": "Traceback\n" + "y" * 8000,
    }
    (log_dir / "orinoco.log").write_text(json.dumps(record) + "\n", encoding="utf-8")
    monkeypatch.setattr(diagnostics, "get_database_path", lambda: database)

    exported = diagnostics.build_error_log()

    assert len(exported.encode("utf-8")) <= 512 * 1024
    assert "test.large" in exported


def test_inference_failure_metadata_is_exported_but_free_form_fields_are_not(tmp_path):
    log_file = tmp_path / "orinoco.log"
    log_file.write_text(json.dumps({
        "timestamp": "2026-12-02T00:20:00+00:00",
        "level": "ERROR",
        "logger": "orinoco.llm.ollama",
        "event_code": "llm.request_failed",
        "request_id": "0123456789abcdef0123456789abcdef",
        "error_code": "empty_answer",
        "failure_stage": "response_validation",
        "model": "qwen3:4b",
        "response_shape": "empty_content",
        "http_status": 503,
        "message": "PRIVATE_PROMPT_AND_REPLY",
        "exception": "private traceback",
    }) + "\n", encoding="utf-8")

    records, _ = diagnostics._safe_recent_log_events(log_file)
    assert '"error_code":"empty_answer"' in records
    assert '"failure_stage":"response_validation"' in records
    assert '"model":"qwen3:4b"' in records
    assert "PRIVATE_PROMPT_AND_REPLY" not in records
    assert "private traceback" not in records


def test_redacted_console_log_contains_safe_event_context_only():
    events = json.dumps({
        "timestamp": "2026-12-02T00:20:00+00:00",
        "level": "ERROR",
        "logger": "orinoco.llm.ollama",
        "event_code": "llm.request_failed",
        "request_id": "0123456789abcdef0123456789abcdef",
        "error_code": "empty_answer",
        "failure_stage": "response_validation",
        "model": "qwen3:4b",
        "message": "PRIVATE_PROMPT_AND_REPLY",
        "exception": "private traceback",
    })
    exported = diagnostics._format_redacted_console_log(events)

    assert "llm.request_failed" in exported
    assert "error=empty_answer" in exported
    assert "stage=response_validation" in exported
    assert "model=qwen3:4b" in exported
    assert "0123456789abcdef0123456789abcdef" in exported
    assert "PRIVATE_PROMPT_AND_REPLY" not in exported
    assert "private traceback" not in exported
    assert "Pterodactyl supervisor console" in exported


def test_pterodactyl_permission_diagnostics_are_exported_safely(tmp_path):
    log_file = tmp_path / "orinoco.log"
    log_file.write_text(json.dumps({
        "timestamp": "2026-12-11T15:38:00+00:00",
        "level": "WARNING",
        "logger": "orinoco.hosting.power_actions",
        "event_code": "hosting.power_permission_denied",
        "request_id": "0123456789abcdef0123456789abcdef",
        "permission_meta_present": True,
        "owner_flag_present": True,
        "owner_flag_value": True,
        "user_permissions_present": True,
        "user_permissions_is_list": True,
        "user_permissions_count": 2,
        "required_permission": "control.restart",
        "granted_permissions": ["control.start", "control.restart", "control.kill"],
        "customer_name": "PRIVATE_CUSTOMER_NAME",
        "token": "PRIVATE_TOKEN",
    }) + "\n", encoding="utf-8")

    records, _ = diagnostics._safe_recent_log_events(log_file)
    payload = json.loads(records)
    assert payload["event_code"] == "hosting.power_permission_denied"
    assert payload["owner_flag_value"] is True
    assert payload["user_permissions_count"] == 2
    assert payload["required_permission"] == "control.restart"
    assert payload["granted_permissions"] == ["control.restart", "control.start"]
    assert "customer_name" not in records
    assert "PRIVATE_TOKEN" not in records

    console = diagnostics._format_redacted_console_log(records)
    assert "hosting.power_permission_denied" in console
    assert "owner=true" in console
    assert "required=control.restart" in console
    assert "permissions_count=2" in console
    assert "control.kill" not in console


def test_performance_history_is_shared_between_worker_processes(tmp_path):
    from orinoco import performance
    from orinoco.db import initialise_database

    database = tmp_path / "shared-performance.sqlite3"
    initialise_database(database)
    performance.clear_for_tests()
    performance.record_generation({
        "timestamp": "2026-12-15T02:30:00+00:00",
        "model": "qwen3:4b-instruct",
        "prompt_tokens": 120, "reply_tokens": 42,
        "prompt_eval_ms": 800.0, "generation_ms": 2100.0,
        "total_model_ms": 2900.0, "wall_time_ms": 3000.0,
        "tokens_per_second": 20.0, "inference_threads": 3,
        "cpu_percent": 40.0, "cpu_count": 4,
        "prompt": "PRIVATE_PROMPT_MUST_NOT_BE_STORED",
        "reply": "PRIVATE_REPLY_MUST_NOT_BE_STORED",
    }, database_path=database)

    performance.clear_for_tests()
    report = performance.recent_performance(database_path=database)
    exported = json.dumps(report)
    assert report["sample_count"] == 1
    assert report["average_tokens_per_second"] == 20.0
    assert report["average_reply_ms"] == 3000.0
    assert report["recent"][0]["inference_threads"] == 3
    assert report["recent"][0]["cpu_count"] == 4
    assert "PRIVATE_PROMPT" not in exported
    assert "PRIVATE_REPLY" not in exported



def test_discord_support_stage_and_correlation_id_survive_safe_exports(tmp_path, monkeypatch):
    database = tmp_path / "data" / "orinoco.sqlite3"
    log_dir = database.parent / "logs"
    log_dir.mkdir(parents=True)
    (log_dir / "discord-worker.log").write_text(json.dumps({
        "timestamp": "2026-12-19T12:00:00+00:00",
        "level": "WARNING",
        "logger": "orinoco.discord.server_manager",
        "event_code": "discord.server_support_failed",
        "request_id": "-",
        "stage": "model_generation",
        "correlation_id": "a1b2c3d4e5f6",
        "message": "PRIVATE_CUSTOMER_PROMPT",
        "exception": "PRIVATE_TRACEBACK",
    }) + "\n", encoding="utf-8")
    monkeypatch.setattr(diagnostics, "get_database_path", lambda: database)

    exported = diagnostics.build_error_log()
    events, _ = diagnostics._safe_recent_log_events(log_dir / "discord-worker.log")
    console = diagnostics._format_redacted_console_log(events)

    assert "discord.server_support_failed" in exported
    assert "Stage: model_generation" in exported
    assert "Correlation ID: a1b2c3d4e5f6" in exported
    payload = json.loads(events)
    assert payload["stage"] == "model_generation"
    assert payload["correlation_id"] == "a1b2c3d4e5f6"
    assert "stage=model_generation" in console
    assert "correlation_id=a1b2c3d4e5f6" in console
    assert "PRIVATE_CUSTOMER_PROMPT" not in exported + events + console
    assert "PRIVATE_TRACEBACK" not in exported + events + console


def test_discord_support_export_rejects_malformed_stage_and_correlation_id(tmp_path):
    log_file = tmp_path / "orinoco.log"
    log_file.write_text(json.dumps({
        "event_code": "discord.server_support_failed",
        "level": "WARNING",
        "logger": "orinoco.discord.server_manager",
        "stage": "model_generation\\nforged",
        "correlation_id": "token=secret",
    }) + "\n", encoding="utf-8")

    exported, _ = diagnostics._safe_recent_log_events(log_file)
    payload = json.loads(exported)

    assert "stage" not in payload
    assert "correlation_id" not in payload
