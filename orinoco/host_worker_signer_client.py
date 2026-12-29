"""Narrow Orinoco-side client for the isolated Host Worker signer.

This module has no key-loading or certificate-signing capability. It can only
request public status or one fixed worker certificate over a local Unix socket.
"""
from __future__ import annotations

import json
import socket
from pathlib import Path
from typing import Any

DEFAULT_SIGNER_SOCKET = Path("/run/orinoco-host-worker-signer/signer.sock")
MAX_REQUEST_BYTES = 16 * 1024
MAX_RESPONSE_BYTES = 96 * 1024
_SOCKET_TIMEOUT_SECONDS = 3.0


class HostWorkerSignerClientError(RuntimeError):
    """The isolated signer is unavailable or rejected a bounded request."""


class HostWorkerSignerClient:
    def __init__(self, socket_path: Path = DEFAULT_SIGNER_SOCKET, *, timeout: float = _SOCKET_TIMEOUT_SECONDS):
        self.socket_path = Path(socket_path)
        if not self.socket_path.is_absolute():
            raise ValueError("signer socket path must be absolute")
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not 0.1 <= timeout <= 5.0:
            raise ValueError("signer socket timeout must be between 0.1 and 5 seconds")
        self.timeout = float(timeout)

    def _request(self, payload: dict[str, object]) -> dict[str, Any]:
        try:
            encoded = (json.dumps(payload, separators=(",", ":"), ensure_ascii=True) + "\\n").encode("ascii")
        except (TypeError, ValueError) as exc:
            raise HostWorkerSignerClientError("signer request could not be encoded") from exc
        if len(encoded) > MAX_REQUEST_BYTES:
            raise HostWorkerSignerClientError("signer request exceeds the size limit")
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
                connection.settimeout(self.timeout)
                connection.connect(str(self.socket_path))
                connection.sendall(encoded)
                with connection.makefile("rb") as stream:
                    response_line = stream.readline(MAX_RESPONSE_BYTES + 1)
        except (OSError, TimeoutError) as exc:
            raise HostWorkerSignerClientError("isolated Host Worker signer is unavailable") from exc
        if not response_line or len(response_line) > MAX_RESPONSE_BYTES or not response_line.endswith(b"\\n"):
            raise HostWorkerSignerClientError("signer returned an invalid response frame")
        try:
            response = json.loads(response_line.decode("utf-8"))
        except (UnicodeError, ValueError) as exc:
            raise HostWorkerSignerClientError("signer returned invalid response data") from exc
        if not isinstance(response, dict) or set(response) not in ({"ok", "result"}, {"ok", "error"}):
            raise HostWorkerSignerClientError("signer returned an unexpected response")
        if response.get("ok") is not True:
            # Do not propagate untrusted service internals into API/UI messages.
            raise HostWorkerSignerClientError("signer rejected the request")
        result = response.get("result")
        if not isinstance(result, dict):
            raise HostWorkerSignerClientError("signer returned an invalid result")
        return result

    def status(self) -> dict[str, Any]:
        result = self._request({"operation": "status"})
        if result.get("ready") is not True:
            raise HostWorkerSignerClientError("signer is not ready")
        certificate = result.get("root_certificate_pem")
        fingerprint = result.get("root_fingerprint_sha256")
        if not isinstance(certificate, str) or not certificate.startswith("-----BEGIN CERTIFICATE-----"):
            raise HostWorkerSignerClientError("signer root trust certificate is missing")
        if not isinstance(fingerprint, str) or len(fingerprint) != 64 or any(c not in "0123456789abcdef" for c in fingerprint):
            raise HostWorkerSignerClientError("signer root fingerprint is invalid")
        return {"ready": True, "root_certificate_pem": certificate, "root_fingerprint_sha256": fingerprint}

    def issue_worker_certificate(self, *, worker_id: str, csr_pem: str) -> dict[str, Any]:
        if not isinstance(worker_id, str) or len(worker_id) != 32 or any(c not in "0123456789abcdef" for c in worker_id):
            raise ValueError("worker identity is invalid")
        if not isinstance(csr_pem, str) or not csr_pem.startswith("-----BEGIN CERTIFICATE REQUEST-----"):
            raise ValueError("worker CSR is invalid")
        result = self._request({
            "operation": "issue_worker_certificate",
            "worker_id": worker_id,
            "csr_pem": csr_pem,
        })
        required = ("worker_id", "serial_number", "fingerprint_sha256", "not_before",
                    "not_after", "certificate_pem", "ca_certificate_pem")
        if any(not isinstance(result.get(field), str) or not result[field] for field in required):
            raise HostWorkerSignerClientError("signer returned incomplete certificate material")
        if result["worker_id"] != worker_id:
            raise HostWorkerSignerClientError("signer returned a different worker identity")
        if "PRIVATE KEY" in result["certificate_pem"] or "PRIVATE KEY" in result["ca_certificate_pem"]:
            raise HostWorkerSignerClientError("signer response unexpectedly contains private key material")
        return result
