from __future__ import annotations

from types import SimpleNamespace

import pytest

import orinoco_host_worker.pairing as pairing
import orinoco_host_worker.worker as worker


def test_pair_cli_reads_token_interactively_and_never_prints_it(monkeypatch, capsys, tmp_path):
    token = "one-time-secret-token"
    calls = []

    def fake_pair_worker(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(
            host_id="host-123",
            worker_id="a" * 32,
            not_after="2027-01-27T12:00:00+00:00",
        )

    monkeypatch.setattr(pairing, "pair_worker", fake_pair_worker)
    monkeypatch.setattr(worker.getpass, "getpass", lambda prompt: token)
    monkeypatch.setattr(worker.sys, "stdin", SimpleNamespace(isatty=lambda: True))

    result = worker.main([
        "--pair",
        "--orinoco-url", "https://orinoco.example.test",
        "--ca-fingerprint", "b" * 64,
        "--state-dir", str(tmp_path / "state"),
    ])

    output = capsys.readouterr().out
    assert result == 0
    assert calls == [{
        "orinoco_url": "https://orinoco.example.test",
        "token": token,
        "state_dir": tmp_path / "state",
        "expected_ca_fingerprint_sha256": "b" * 64,
        "heartbeat_url": None,
    }]
    assert "host-123" in output
    assert "not Verified" in output
    assert token not in output


def test_pair_cli_requires_interactive_token_input(monkeypatch, tmp_path, capsys):
    called = False

    def fake_pair_worker(**kwargs):
        nonlocal called
        called = True

    monkeypatch.setattr(pairing, "pair_worker", fake_pair_worker)
    monkeypatch.setattr(worker.sys, "stdin", SimpleNamespace(isatty=lambda: False))
    result = worker.main([
            "--pair",
            "--orinoco-url", "https://orinoco.example.test",
            "--ca-fingerprint", "b" * 64,
            "--state-dir", str(tmp_path / "state"),
        ])
    assert result == 1
    assert called is False
    assert "entered interactively" in capsys.readouterr().err


def test_pair_cli_requires_url_and_ca_fingerprint():
    with pytest.raises(SystemExit):
        worker.main(["--pair"])
    with pytest.raises(SystemExit):
        worker.main(["--pair", "--orinoco-url", "https://orinoco.example.test"])



def test_pair_cli_passes_dedicated_heartbeat_url(monkeypatch, capsys, tmp_path):
    calls = []

    def fake_pair_worker(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(
            host_id="host-123",
            worker_id="a" * 32,
            not_after="2027-01-27T12:00:00+00:00",
        )

    monkeypatch.setattr(pairing, "pair_worker", fake_pair_worker)
    monkeypatch.setattr(worker.getpass, "getpass", lambda prompt: "one-time-secret-token")
    monkeypatch.setattr(worker.sys, "stdin", SimpleNamespace(isatty=lambda: True))
    result = worker.main([
        "--pair",
        "--orinoco-url", "https://orinoco.example.test",
        "--heartbeat-url", "https://worker.example.test",
        "--ca-fingerprint", "b" * 64,
        "--state-dir", str(tmp_path / "state"),
    ])
    output = capsys.readouterr().out
    assert result == 0
    assert calls[0]["heartbeat_url"] == "https://worker.example.test"
    assert "Dedicated mTLS heartbeat endpoint configured" in output


def test_pair_cli_rejects_heartbeat_url_without_pairing():
    with pytest.raises(SystemExit):
        worker.main(["--heartbeat-url", "https://worker.example.test"])
