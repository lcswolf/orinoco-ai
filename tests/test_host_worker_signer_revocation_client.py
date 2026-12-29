from __future__ import annotations

import json
import socket
import threading
from pathlib import Path

import pytest

from orinoco.host_worker_signer_client import HostWorkerSignerClient


def test_revoke_worker_certificate_uses_fixed_serial_operation(tmp_path: Path):
    path = tmp_path / "signer.sock"
    captured: list[dict[str, object]] = []
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listener.bind(str(path))
    listener.listen(1)

    def run() -> None:
        try:
            conn, _ = listener.accept()
            with conn:
                with conn.makefile("rb") as stream:
                    captured.append(json.loads(stream.readline(16 * 1024 + 1)))
                conn.sendall(json.dumps({"ok": True, "result": {
                    "revoked": True, "serial_number": "123456", "crl_number": 9
                }}).encode() + b"\\n")
        finally:
            listener.close()

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    result = HostWorkerSignerClient(path).revoke_worker_certificate("123456")
    thread.join(timeout=1)
    assert result == {"revoked": True, "serial_number": "123456", "crl_number": 9}
    assert captured == [{"operation": "revoke_worker_certificate", "serial_number": "123456"}]


def test_revoke_rejects_invalid_serial_before_socket_access(tmp_path: Path):
    with pytest.raises(ValueError, match="serial"):
        HostWorkerSignerClient(tmp_path / "missing.sock").revoke_worker_certificate("../bad")
