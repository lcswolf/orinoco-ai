"""Narrow Orinoco-side client for the isolated Host Worker signer.

This module has no key-loading or certificate-signing capability. It can only
request public status or one fixed worker certificate over a local Unix socket.
"""
from __future__ import annotations

import json
import socket
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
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
            encoded = (json.dumps(payload, separators=(",", ":"), ensure_ascii=True) + "\n").encode("ascii")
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
        if not response_line or len(response_line) > MAX_RESPONSE_BYTES or not response_line.endswith(b"\n"):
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
        try:
            parsed_root = x509.load_pem_x509_certificate(certificate.encode("ascii"))
            actual_fingerprint = parsed_root.fingerprint(hashes.SHA256()).hex()
            constraints = parsed_root.extensions.get_extension_for_class(x509.BasicConstraints).value
            usage = parsed_root.extensions.get_extension_for_class(x509.KeyUsage).value
            parsed_root.public_key().verify(parsed_root.signature, parsed_root.tbs_certificate_bytes)
        except (ValueError, UnicodeError, x509.ExtensionNotFound, InvalidSignature, AttributeError) as exc:
            raise HostWorkerSignerClientError("signer root certificate failed validation") from exc
        if actual_fingerprint != fingerprint or parsed_root.subject != parsed_root.issuer:
            raise HostWorkerSignerClientError("signer root fingerprint or identity is inconsistent")
        if not constraints.ca or constraints.path_length != 1 or not usage.key_cert_sign or not usage.crl_sign:
            raise HostWorkerSignerClientError("signer root constraints are invalid")
        now = datetime.now(timezone.utc)
        if parsed_root.not_valid_before_utc > now or parsed_root.not_valid_after_utc <= now:
            raise HostWorkerSignerClientError("signer root certificate is not currently valid")
        intermediate_pem = result.get("intermediate_certificate_pem")
        crl_pem = result.get("crl_pem")
        crl_number = result.get("crl_number")
        if not isinstance(intermediate_pem, str) or not isinstance(crl_pem, str):
            raise HostWorkerSignerClientError("signer intermediate or revocation list is missing")
        if isinstance(crl_number, bool) or not isinstance(crl_number, int) or crl_number < 1:
            raise HostWorkerSignerClientError("signer CRL number is invalid")
        try:
            intermediate = x509.load_pem_x509_certificate(intermediate_pem.encode("ascii"))
            crl = x509.load_pem_x509_crl(crl_pem.encode("ascii"))
            intermediate_key = intermediate.public_key()
            root_key = parsed_root.public_key()
            if not isinstance(intermediate_key, Ed25519PublicKey) or not isinstance(root_key, Ed25519PublicKey):
                raise HostWorkerSignerClientError("signer CA chain uses an unsupported key type")
            root_key.verify(intermediate.signature, intermediate.tbs_certificate_bytes)
            intermediate_constraints = intermediate.extensions.get_extension_for_class(x509.BasicConstraints).value
            intermediate_usage = intermediate.extensions.get_extension_for_class(x509.KeyUsage).value
            if intermediate.issuer != parsed_root.subject or not intermediate_constraints.ca or intermediate_constraints.path_length != 0 or not intermediate_usage.key_cert_sign or not intermediate_usage.crl_sign:
                raise HostWorkerSignerClientError("signer intermediate constraints or issuer are invalid")
            if intermediate.not_valid_before_utc > now or intermediate.not_valid_after_utc <= now:
                raise HostWorkerSignerClientError("signer intermediate is not currently valid")
            if crl.issuer != intermediate.subject:
                raise HostWorkerSignerClientError("signer CRL issuer is invalid")
            intermediate_key.verify(crl.signature, crl.tbs_certlist_bytes)
            actual_crl_number = crl.extensions.get_extension_for_class(x509.CRLNumber).value.crl_number
            if actual_crl_number != crl_number or crl.next_update_utc <= now or crl.last_update_utc > now:
                raise HostWorkerSignerClientError("signer CRL is stale or inconsistent")
        except HostWorkerSignerClientError:
            raise
        except (ValueError, UnicodeError, x509.ExtensionNotFound, InvalidSignature, AttributeError) as exc:
            raise HostWorkerSignerClientError("signer intermediate or CRL failed validation") from exc
        return {"ready": True, "root_certificate_pem": certificate,
                "root_fingerprint_sha256": fingerprint,
                "intermediate_certificate_pem": intermediate_pem,
                "crl_pem": crl_pem, "crl_number": crl_number}

    def revoke_worker_certificate(self, serial_number: str) -> dict[str, Any]:
        if not isinstance(serial_number, str) or not serial_number.isascii() or not serial_number.isdigit() or not 1 <= len(serial_number) <= 48:
            raise ValueError("certificate serial is invalid")
        result = self._request({"operation": "revoke_worker_certificate", "serial_number": serial_number})
        if result.get("revoked") is not True or result.get("serial_number") != serial_number:
            raise HostWorkerSignerClientError("signer did not confirm certificate revocation")
        number = result.get("crl_number")
        if isinstance(number, bool) or not isinstance(number, int) or number < 1:
            raise HostWorkerSignerClientError("signer returned an invalid CRL number")
        return {"revoked": True, "serial_number": serial_number, "crl_number": number}

    def issue_worker_certificate(self, *, worker_id: str, csr_pem: str, expected_root_fingerprint_sha256: str) -> dict[str, Any]:
        if not isinstance(worker_id, str) or len(worker_id) != 32 or any(c not in "0123456789abcdef" for c in worker_id):
            raise ValueError("worker identity is invalid")
        if not isinstance(csr_pem, str) or not csr_pem.startswith("-----BEGIN CERTIFICATE REQUEST-----"):
            raise ValueError("worker CSR is invalid")
        try:
            csr = x509.load_pem_x509_csr(csr_pem.encode("ascii"))
            csr_san = csr.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
            if (not csr.is_signature_valid or not isinstance(csr.public_key(), Ed25519PublicKey)
                    or csr.subject.get_attributes_for_oid(NameOID.COMMON_NAME)[0].value != worker_id
                    or csr_san.get_values_for_type(x509.UniformResourceIdentifier) != [f"urn:orinoco:worker:{worker_id}"]
                    or len(csr.extensions) != 1 or len(csr_san) != 1):
                raise ValueError("CSR identity is invalid")
        except (ValueError, UnicodeError, x509.ExtensionNotFound, IndexError) as exc:
            raise ValueError("worker CSR is invalid") from exc
        if not isinstance(expected_root_fingerprint_sha256, str) or len(expected_root_fingerprint_sha256) != 64 or any(c not in "0123456789abcdef" for c in expected_root_fingerprint_sha256):
            raise ValueError("expected root fingerprint is invalid")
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
        self._validate_certificate_chain(result, worker_id, expected_root_fingerprint_sha256, csr.public_key())
        return result

    @staticmethod
    def _validate_certificate_chain(result: dict[str, Any], worker_id: str, expected_root_fingerprint: str, expected_worker_public_key: Ed25519PublicKey) -> None:
        try:
            chain = x509.load_pem_x509_certificates(result["certificate_pem"].encode("ascii"))
            roots = x509.load_pem_x509_certificates(result["ca_certificate_pem"].encode("ascii"))
            if len(chain) != 2 or len(roots) != 1:
                raise HostWorkerSignerClientError("signer returned an unexpected certificate-chain length")
            leaf, intermediate = chain
            root = roots[0]
            if root.fingerprint(hashes.SHA256()).hex() != expected_root_fingerprint:
                raise HostWorkerSignerClientError("signer root does not match the pinned root fingerprint")
            if leaf.issuer != intermediate.subject or intermediate.issuer != root.subject or root.subject != root.issuer:
                raise HostWorkerSignerClientError("signer certificate chain has unexpected issuer names")
            if leaf.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo) != expected_worker_public_key.public_bytes(__import__("cryptography").hazmat.primitives.serialization.Encoding.DER, __import__("cryptography").hazmat.primitives.serialization.PublicFormat.SubjectPublicKeyInfo):
                raise HostWorkerSignerClientError("issued certificate public key does not match the worker CSR")
            for cert, issuer in ((leaf, intermediate), (intermediate, root), (root, root)):
                issuer_key = issuer.public_key()
                if not isinstance(issuer_key, Ed25519PublicKey):
                    raise HostWorkerSignerClientError("signer certificate chain uses an unsupported key type")
                issuer_key.verify(cert.signature, cert.tbs_certificate_bytes)
            leaf_constraints = leaf.extensions.get_extension_for_class(x509.BasicConstraints).value
            intermediate_constraints = intermediate.extensions.get_extension_for_class(x509.BasicConstraints).value
            root_constraints = root.extensions.get_extension_for_class(x509.BasicConstraints).value
            leaf_usage = leaf.extensions.get_extension_for_class(x509.KeyUsage).value
            leaf_extended_usage = leaf.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
            intermediate_usage = intermediate.extensions.get_extension_for_class(x509.KeyUsage).value
            root_usage = root.extensions.get_extension_for_class(x509.KeyUsage).value
            san = leaf.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
            if leaf.subject.get_attributes_for_oid(NameOID.COMMON_NAME)[0].value != worker_id:
                raise HostWorkerSignerClientError("issued certificate subject does not match worker identity")
            if san.get_values_for_type(x509.UniformResourceIdentifier) != [f"urn:orinoco:worker:{worker_id}"] or len(san) != 1:
                raise HostWorkerSignerClientError("issued certificate SAN does not match worker identity")
            if (leaf_constraints.ca or not leaf_usage.digital_signature or leaf_usage.content_commitment
                    or leaf_usage.key_encipherment or leaf_usage.data_encipherment or leaf_usage.key_agreement
                    or leaf_usage.key_cert_sign or leaf_usage.crl_sign
                    or list(leaf_extended_usage) != [ExtendedKeyUsageOID.CLIENT_AUTH]):
                raise HostWorkerSignerClientError("issued certificate is not a client-only leaf")
            if not intermediate_constraints.ca or intermediate_constraints.path_length != 0 or not intermediate_usage.key_cert_sign or not intermediate_usage.crl_sign:
                raise HostWorkerSignerClientError("intermediate certificate constraints are invalid")
            if not root_constraints.ca or root_constraints.path_length != 1 or not root_usage.key_cert_sign or not root_usage.crl_sign:
                raise HostWorkerSignerClientError("root certificate constraints are invalid")
            now = datetime.now(timezone.utc)
            for cert in (leaf, intermediate, root):
                if cert.not_valid_before_utc > now or cert.not_valid_after_utc <= now:
                    raise HostWorkerSignerClientError("signer returned an expired or not-yet-valid certificate")
            if (intermediate.not_valid_before_utc < root.not_valid_before_utc
                    or intermediate.not_valid_after_utc > root.not_valid_after_utc
                    or leaf.not_valid_before_utc < intermediate.not_valid_before_utc
                    or leaf.not_valid_after_utc > intermediate.not_valid_after_utc):
                raise HostWorkerSignerClientError("signer certificate validity exceeds its issuer")
            if leaf.not_valid_after_utc - leaf.not_valid_before_utc > timedelta(hours=24, minutes=3):
                raise HostWorkerSignerClientError("issued leaf certificate exceeds the fixed lifetime")
            actual_leaf_fingerprint = leaf.fingerprint(hashes.SHA256()).hex()
            if actual_leaf_fingerprint != result["fingerprint_sha256"] or str(leaf.serial_number) != result["serial_number"]:
                raise HostWorkerSignerClientError("issued certificate metadata does not match the certificate")
        except HostWorkerSignerClientError:
            raise
        except (ValueError, UnicodeError, x509.ExtensionNotFound, InvalidSignature, IndexError, AttributeError) as exc:
            raise HostWorkerSignerClientError("signer certificate chain failed validation") from exc
