from __future__ import annotations

import json
import sys
from types import SimpleNamespace
from datetime import datetime, timezone
from pathlib import Path

import pytest

from orinoco_host_worker.worker import (
    MAX_RECORD_BYTES,
    _memory_bytes,
    _read_os_release,
    write_snapshot,
)

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)


def test_os_release_parser_reads_only_identity_fields(tmp_path: Path):
    source = tmp_path / "os-release"
    source.write_text('ID=ubuntu\nVERSION_ID="24.04"\nSECRET=not-copied\n', encoding="utf-8")
    assert _read_os_release(source) == ("ubuntu", "24.04")


def test_memory_reader_returns_bytes_or_none(tmp_path: Path):
    source = tmp_path / "meminfo"
    source.write_text("MemTotal:       1024 kB\n", encoding="ascii")
    assert _memory_bytes(source) == 1024 * 1024
    source.write_text("MemFree: 10 kB\n", encoding="ascii")
    assert _memory_bytes(source) is None


def test_snapshot_is_atomic_private_and_bounded(tmp_path: Path, monkeypatch):
    import orinoco_host_worker.worker as worker

    monkeypatch.setattr(worker, "collect_snapshot", lambda now=None: {
        "schema_version": 1, "observed_at": NOW.isoformat(), "wings_service_state": "active"
    })
    target = write_snapshot(tmp_path, now=NOW)
    payload = json.loads(target.read_text(encoding="utf-8"))
    assert payload["schema_version"] == 1
    assert payload["wings_service_state"] == "active"
    assert target.stat().st_mode & 0o777 == 0o600
    assert target.stat().st_size <= MAX_RECORD_BYTES
    assert sorted(path.name for path in tmp_path.iterdir()) == ["heartbeat.json"]


def test_snapshot_rejects_relative_directory():
    with pytest.raises(ValueError):
        write_snapshot(Path("relative"), now=NOW)


def test_snapshot_refuses_symlink_target(tmp_path: Path, monkeypatch):
    import orinoco_host_worker.worker as worker

    monkeypatch.setattr(worker, "collect_snapshot", lambda now=None: {"schema_version": 1})
    outside = tmp_path / "outside"
    outside.write_text("untouched", encoding="utf-8")
    (tmp_path / "heartbeat.json").symlink_to(outside)
    with pytest.raises(OSError):
        write_snapshot(tmp_path, now=NOW)
    assert outside.read_text(encoding="utf-8") == "untouched"


def test_installer_copies_all_worker_runtime_modules():
    installer = Path(__file__).resolve().parents[1] / "scripts" / "install-host-worker.sh"
    content = installer.read_text(encoding="utf-8")
    for module in ("__init__.py", "worker.py", "resources.py", "identity.py", "pairing.py", "heartbeat.py"):
        assert f'"$WORKER_SOURCE/{module}"' in content


def test_installer_rejects_symlinked_privileged_paths():
    installer = Path(__file__).resolve().parents[1] / "scripts" / "install-host-worker.sh"
    content = installer.read_text(encoding="utf-8")
    assert '[[ ! -L "$protected_path" ]]' in content
    for protected_path in (
        '/opt',
        '"$INSTALL_DIR"',
        '"$INSTALL_DIR/venv"',
        '"$INSTALL_DIR/orinoco_host_worker"',
        '/var',
        '/var/lib',
        '"$STATE_DIR"',
        "/etc",
        "/etc/systemd",
        "/etc/systemd/system",
        "/etc/systemd/system/orinoco-host-worker.service",
        "/etc/systemd/system/orinoco-host-worker.timer",
    ):
        assert protected_path in content

def test_systemd_worker_is_unprivileged_and_network_restricted():
    root = Path(__file__).resolve().parents[1]
    service = (root / "deploy" / "host-worker" / "orinoco-host-worker.service").read_text(encoding="utf-8")
    timer = (root / "deploy" / "host-worker" / "orinoco-host-worker.timer").read_text(encoding="utf-8")

    assert "Type=oneshot" in service
    assert "User=orinoco-worker" in service
    assert "Group=orinoco-worker" in service
    for directive in (
        "NoNewPrivileges=true",
        "PrivateTmp=true",
        "ProtectSystem=strict",
        "ProtectHome=true",
        "ProtectKernelTunables=true",
        "ProtectKernelModules=true",
        "ProtectControlGroups=true",
        "RestrictSUIDSGID=true",
        "LockPersonality=true",
        "MemoryDenyWriteExecute=true",
        "RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6",
        "ReadWritePaths=/var/lib/orinoco-host-worker",
        "UMask=0077",
    ):
        assert directive in service
    assert "OnBootSec=30s" in timer
    assert "OnUnitActiveSec=90s" in timer
    assert "Persistent=true" not in timer
    assert "RandomizedDelaySec=15s" in timer


def test_uninstaller_rejects_symlinked_privileged_paths():
    uninstaller = Path(__file__).resolve().parents[1] / "scripts" / "uninstall-host-worker.sh"
    content = uninstaller.read_text(encoding="utf-8")
    assert '[[ ! -L "$protected_path" ]]' in content
    for protected_path in (
        '/opt',
        '/var/lib',
        '"$STATE_DIR/heartbeat.json"',
        '/etc/systemd/system',
        '/etc/systemd/system/orinoco-host-worker.service',
        '/etc/systemd/system/orinoco-host-worker.timer',
    ):
        assert protected_path in content


def test_uninstaller_preserves_state_by_default_and_requires_explicit_purge():
    uninstaller = Path(__file__).resolve().parents[1] / "scripts" / "uninstall-host-worker.sh"
    content = uninstaller.read_text(encoding="utf-8")
    assert '[[ "${1:-}" == "" || "${1:-}" == "--purge-state" ]]' in content
    assert 'rm -rf -- "$STATE_DIR"' in content
    assert 'chown root:root "$STATE_DIR/heartbeat.json"' in content
    assert 'chown root:root "$STATE_DIR"' in content



def test_pair_cli_accepts_dedicated_heartbeat_url_alias(tmp_path, monkeypatch):
    import orinoco_host_worker.pairing as pairing
    import orinoco_host_worker.worker as worker

    calls = {}
    def fake_pair_worker(**kwargs):
        calls.update(kwargs)
        return SimpleNamespace(
            host_id="host-test",
            worker_id="worker-test",
            not_after="2030-01-01T00:00:00+00:00",
        )

    class _InteractiveStdin:
        def isatty(self):
            return True

    monkeypatch.setattr(worker.sys, "stdin", _InteractiveStdin())
    monkeypatch.setattr(worker.getpass, "getpass", lambda prompt: "one-time-token")
    monkeypatch.setattr(pairing, "pair_worker", fake_pair_worker)

    result = worker.main([
        "--state-dir", str(tmp_path / "state"),
        "--pair",
        "--orinoco-url", "https://orinoco.example.test",
        "--heartbeat-url", "https://worker.orinoco.example.test",
        "--ca-fingerprint", "a" * 64,
    ])
    assert result == 0
    assert calls["worker_url"] == "https://worker.orinoco.example.test"


def test_pair_cli_requires_dedicated_heartbeat_url(tmp_path):
    import orinoco_host_worker.worker as worker

    with pytest.raises(SystemExit) as error:
        worker.main([
            "--state-dir", str(tmp_path / "state"),
            "--pair",
            "--orinoco-url", "https://orinoco.example.test",
            "--ca-fingerprint", "a" * 64,
        ])
    assert error.value.code == 2
