from __future__ import annotations

import json
import socket
import threading
from pathlib import Path

import pytest

from orinoco.host_worker_signer_client import (
    HostWorkerSignerClient,
    HostWorkerSignerClientError,
)


def _one_shot_signer(path: Path, response: dict[str, object], captured: list[dict[str, object]] | None = None):
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listener.bind(str(path))
    listener.listen(1)

    def run() -> None:
        try:
            connection, _ = listener.accept()
            with connection:
                with connection.makefile("rb") as stream:
                    request = json.loads(stream.readline(16 * 1024 + 1))
                if captured is not None:
                    captured.append(request)
                connection.sendall((json.dumps(response, separators=(",", ":")) + "\\n").encode())
        finally:
            listener.close()

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return thread


def test_status_uses_fixed_unix_socket_operation_and_validates_root(tmp_path: Path):
    path = tmp_path / "signer.sock"
    captured: list[dict[str, object]] = []
    root = "-----BEGIN CERTIFICATE-----\\npublic-root\\n-----END CERTIFICATE-----\\n"
    _one_shot_signer(path, {"ok": True, "result": {
        "ready": True, "root_certificate_pem": root, "root_fingerprint_sha256": "a" * 64
    }}, captured)
    result = HostWorkerSignerClient(path).status()
    assert result["root_certificate_pem"] == root
    assert captured == [{"operation": "status"}]


def test_issue_worker_certificate_sends_only_fixed_fields(tmp_path: Path):
    path = tmp_path / "signer.sock"
    captured: list[dict[str, object]] = []
    response = {"ok": True, "result": {
        "worker_id": "b" * 32, "serial_number": "123", "fingerprint_sha256": "c" * 64,
        "not_before": "2026-12-29T00:00:00+00:00", "not_after": "2026-12-30T00:00:00+00:00",
        "certificate_pem": "-----BEGIN CERTIFICATE-----\\nleaf+intermediate\\n",
        "ca_certificate_pem": "-----BEGIN CERTIFICATE-----\\nroot\\n",
    }}
    _one_shot_signer(path, response, captured)
    csr = "-----BEGIN CERTIFICATE REQUEST-----\\npublic-csr\\n"
    result = HostWorkerSignerClient(path).issue_worker_certificate(worker_id="b" * 32, csr_pem=csr)
    assert result["worker_id"] == "b" * 32
    assert captured == [{"operation": "issue_worker_certificate", "worker_id": "b" * 32, "csr_pem": csr}]


@pytest.mark.parametrize("response", [
    b"",
    b"not-json\\n",
    (b" " * (96 * 1024 + 1)),
    json.dumps({"ok": False, "error": "details"}).encode() + b"\\n",
    json.dumps({"ok": True, "result": []}).encode() + b"\\n",
])
def test_rejects_invalid_signer_responses(tmp_path: Path, response: bytes):
    path = tmp_path / "signer.sock"
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listener.bind(str(path))
    listener.listen(1)

    def run() -> None:
        try:
            conn, _ = listener.accept()
            with conn:
                conn.recv(16 * 1024)
                conn.sendall(response)
        finally:
            listener.close()

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    with pytest.raises(HostWorkerSignerClientError):
        HostWorkerSignerClient(path).status()
    thread.join(timeout=1)


def test_rejects_relative_socket_path_and_invalid_identity(tmp_path: Path):
    with pytest.raises(ValueError, match="absolute"):
        HostWorkerSignerClient(Path("relative.sock"))
    with pytest.raises(ValueError, match="identity"):
        HostWorkerSignerClient(tmp_path / "signer.sock").issue_worker_certificate(
            worker_id="not-a-worker-id", csr_pem="-----BEGIN CERTIFICATE REQUEST-----"
        )
