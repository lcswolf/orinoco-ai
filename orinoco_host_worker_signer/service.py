"""Fixed-operation Unix-socket issuer for Host Worker leaf certificates.

The service owns the online intermediate private key. Orinoco receives only
public trust material and may request one constrained worker certificate.
"""
from __future__ import annotations

import hashlib
import json
import os
import socket
import stat
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

MAX_REQUEST_BYTES = 16 * 1024
LEAF_LIFETIME = timedelta(hours=24)
CRL_LIFETIME = timedelta(minutes=30)
CRL_REFRESH_BEFORE = timedelta(minutes=10)
WORKER_ID_LENGTH = 32


class SignerError(RuntimeError):
    pass


def _load_cert(path: Path) -> x509.Certificate:
    data = path.read_bytes()
    if len(data) > 64 * 1024:
        raise SignerError("certificate exceeds size limit")
    return x509.load_pem_x509_certificate(data)


def _verify_ed25519_certificate(cert: x509.Certificate, issuer: x509.Certificate) -> None:
    key = issuer.public_key()
    if not isinstance(key, Ed25519PublicKey):
        raise SignerError("only Ed25519 CA certificates are supported")
    try:
        key.verify(cert.signature, cert.tbs_certificate_bytes)
    except InvalidSignature as exc:
        raise SignerError("certificate chain signature is invalid") from exc


def _read_regular_file(path: Path, *, private: bool, max_bytes: int = 64 * 1024) -> bytes:
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    descriptor = -1
    try:
        descriptor = os.open(path, flags)
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid():
            raise SignerError("signer material must be a regular file owned by the signer identity")
        if private and info.st_mode & 0o077:
            raise SignerError("intermediate private key must be owner-only")
        if not private and info.st_mode & 0o022:
            raise SignerError("public trust files must not be writable by group or other")
        if info.st_size > max_bytes:
            raise SignerError("signer material exceeds size limit")
        with os.fdopen(descriptor, "rb") as handle:
            descriptor = -1
            data = handle.read(max_bytes + 1)
        if len(data) > max_bytes:
            raise SignerError("signer material exceeds size limit")
        return data
    except SignerError:
        raise
    except OSError as exc:
        raise SignerError("signer material could not be read safely") from exc
    finally:
        if descriptor >= 0:
            os.close(descriptor)

class IntermediateSigner:
    def __init__(self, state_dir: Path, *, allowed_app_uid: int, audit_path: Path, public_crl_path: Path | None = None):
        self.state_dir = Path(state_dir)
        if isinstance(allowed_app_uid, bool) or not isinstance(allowed_app_uid, int) or allowed_app_uid < 1:
            raise ValueError("allowed application UID must be a positive integer")
        self.allowed_app_uid = allowed_app_uid
        self.audit_path = Path(audit_path)
        if not self.state_dir.is_absolute() or not self.audit_path.is_absolute():
            raise ValueError("signer paths must be absolute")
        self.key_path = self.state_dir / "intermediate-key.pem"
        self.intermediate_path = self.state_dir / "intermediate-cert.pem"
        self.root_path = self.state_dir / "root-cert.pem"
        self.revocations_path = self.state_dir / "revocations.json"
        self.crl_path = self.state_dir / "worker-intermediate.crl.pem"
        self.public_crl_path = Path(public_crl_path) if public_crl_path is not None else None
        if self.public_crl_path is not None and not self.public_crl_path.is_absolute():
            raise ValueError("public CRL path must be absolute")

    def _ensure_state_directory(self) -> None:
        try:
            info = self.state_dir.lstat()
        except OSError as exc:
            raise SignerError("signer state directory is unavailable") from exc
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
            raise SignerError("signer state directory must be private and signer-owned")

    def _load_chain(self) -> tuple[Ed25519PrivateKey, x509.Certificate, x509.Certificate]:
        self._ensure_state_directory()
        key = serialization.load_pem_private_key(_read_regular_file(self.key_path, private=True), password=None)
        intermediate = x509.load_pem_x509_certificate(_read_regular_file(self.intermediate_path, private=False))
        root = x509.load_pem_x509_certificate(_read_regular_file(self.root_path, private=False))
        if not isinstance(key, Ed25519PrivateKey):
            raise SignerError("intermediate key must be Ed25519")
        if intermediate.issuer != root.subject or root.subject != root.issuer:
            raise SignerError("configured CA chain has unexpected issuer names")
        if not isinstance(intermediate.public_key(), type(key.public_key())):
            raise SignerError("intermediate certificate key type is invalid")
        if key.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo) != intermediate.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo):
            raise SignerError("intermediate private key does not match certificate")
        for cert, issuer in ((intermediate, root), (root, root)):
            issuer_key = issuer.public_key()
            if not isinstance(issuer_key, Ed25519PublicKey):
                raise SignerError("only Ed25519 CA certificates are supported")
            try:
                issuer_key.verify(cert.signature, cert.tbs_certificate_bytes)
            except InvalidSignature as exc:
                raise SignerError("CA chain signature validation failed") from exc
        now = datetime.now(timezone.utc)
        for cert in (intermediate, root):
            if cert.not_valid_before_utc > now or cert.not_valid_after_utc <= now:
                raise SignerError("CA chain contains an expired or not-yet-valid certificate")
            constraints = cert.extensions.get_extension_for_class(x509.BasicConstraints).value
            usage = cert.extensions.get_extension_for_class(x509.KeyUsage).value
            if not constraints.ca or not usage.key_cert_sign or not usage.crl_sign:
                raise SignerError("CA certificate constraints are invalid")
            if not cert.extensions.get_extension_for_class(x509.BasicConstraints).critical:
                raise SignerError("CA basic constraints must be critical")
        root_constraints = root.extensions.get_extension_for_class(x509.BasicConstraints).value
        intermediate_constraints = intermediate.extensions.get_extension_for_class(x509.BasicConstraints).value
        if root_constraints.path_length != 1 or intermediate_constraints.path_length != 0:
            raise SignerError("root and intermediate path-length constraints are invalid")
        if intermediate.not_valid_before_utc < root.not_valid_before_utc or intermediate.not_valid_after_utc > root.not_valid_after_utc:
            raise SignerError("intermediate validity must be contained within root validity")
        return key, intermediate, root

    def _load_revocations(self) -> tuple[int, list[int]]:
        try:
            raw = _read_regular_file(self.revocations_path, private=True, max_bytes=256 * 1024)
        except SignerError as exc:
            if not self.revocations_path.exists() and not self.revocations_path.is_symlink():
                return 0, []
            raise exc
        try:
            payload = json.loads(raw.decode("ascii"))
            number = payload["crl_number"]
            serials = payload["serials"]
        except (ValueError, UnicodeError, KeyError, TypeError) as exc:
            raise SignerError("revocation ledger is invalid") from exc
        if isinstance(number, bool) or not isinstance(number, int) or number < 0 or not isinstance(serials, list) or len(serials) > 4096:
            raise SignerError("revocation ledger is invalid")
        if any(isinstance(item, bool) or not isinstance(item, int) or item < 1 or item.bit_length() > 159 for item in serials) or len(set(serials)) != len(serials):
            raise SignerError("revocation ledger contains invalid serials")
        return number, sorted(serials)

    def _write_private_state(self, path: Path, payload: bytes) -> None:
        directory_info = self.state_dir.lstat()
        if stat.S_ISLNK(directory_info.st_mode) or not stat.S_ISDIR(directory_info.st_mode) or directory_info.st_uid != os.geteuid() or directory_info.st_mode & 0o077:
            raise SignerError("signer state directory must be private and signer-owned")
        temporary = self.state_dir / f".{path.name}.{os.getpid()}.{time.monotonic_ns()}.tmp"
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
        try:
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, path)
            directory_fd = os.open(self.state_dir, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        except OSError as exc:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
            raise SignerError("signer state could not be persisted safely") from exc

    def _build_crl(self, key: Ed25519PrivateKey, intermediate: x509.Certificate, *, number: int, serials: list[int]) -> bytes:
        now = datetime.now(timezone.utc)
        builder = (x509.CertificateRevocationListBuilder().issuer_name(intermediate.subject)
            .last_update(now).next_update(now + CRL_LIFETIME)
            .add_extension(x509.CRLNumber(number), critical=False))
        for serial in serials:
            revoked = (x509.RevokedCertificateBuilder().serial_number(serial)
                .revocation_date(now)
                .add_extension(x509.CRLReason(x509.ReasonFlags.unspecified), critical=False)
                .build())
            builder = builder.add_revoked_certificate(revoked)
        return builder.sign(private_key=key, algorithm=None).public_bytes(serialization.Encoding.PEM)

    def _publish_public_crl(self, pem: bytes) -> None:
        """Atomically publish only the signed public CRL outside private signer state."""
        if self.public_crl_path is None:
            return
        parent = self.public_crl_path.parent
        try:
            info = parent.lstat()
        except OSError as exc:
            raise SignerError("public CRL directory is unavailable") from exc
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o007:
            raise SignerError("public CRL directory must be signer-owned and not accessible by other")
        temporary = parent / f".{self.public_crl_path.name}.{os.getpid()}.{time.monotonic_ns()}.tmp"
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o640)
        try:
            with os.fdopen(descriptor, "wb") as handle:
                handle.write(pem)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, self.public_crl_path)
            directory_fd = os.open(parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        except OSError as exc:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
            raise SignerError("public CRL could not be published safely") from exc

    def _current_crl(self, key: Ed25519PrivateKey, intermediate: x509.Certificate) -> tuple[int, bytes]:
        number, serials = self._load_revocations()
        try:
            if self.crl_path.is_symlink():
                raise SignerError("signer CRL must not be a symlink")
            raw = _read_regular_file(self.crl_path, private=False, max_bytes=256 * 1024)
            crl = x509.load_pem_x509_crl(raw)
            crl_number = crl.extensions.get_extension_for_class(x509.CRLNumber).value.crl_number
            if crl_number == number and crl.issuer == intermediate.subject:
                intermediate.public_key().verify(crl.signature, crl.tbs_certlist_bytes)
                if crl.next_update_utc - datetime.now(timezone.utc) > CRL_REFRESH_BEFORE:
                    self._publish_public_crl(raw)
                    return number, raw
        except (SignerError, ValueError, x509.ExtensionNotFound, InvalidSignature, AttributeError):
            pass
        number += 1
        pem = self._build_crl(key, intermediate, number=number, serials=serials)
        self._write_private_state(self.revocations_path, json.dumps(
            {"crl_number": number, "serials": serials}, sort_keys=True, separators=(",", ":")
        ).encode("ascii"))
        self._write_private_state(self.crl_path, pem)
        self._publish_public_crl(pem)
        return number, pem

    def revoke(self, serial_number: str) -> dict[str, Any]:
        if not isinstance(serial_number, str) or not serial_number.isascii() or not serial_number.isdigit() or not 1 <= len(serial_number) <= 48:
            raise SignerError("certificate serial is invalid")
        serial = int(serial_number)
        if serial < 1 or serial.bit_length() > 159:
            raise SignerError("certificate serial is invalid")
        key, intermediate, _ = self._load_chain()
        number, serials = self._load_revocations()
        if serial not in serials:
            serials.append(serial)
            serials.sort()
            number += 1
            self._write_private_state(self.revocations_path, json.dumps(
                {"crl_number": number, "serials": serials}, sort_keys=True, separators=(",", ":")
            ).encode("ascii"))
            crl_pem = self._build_crl(key, intermediate, number=number, serials=serials)
            self._write_private_state(self.crl_path, crl_pem)
            self._publish_public_crl(crl_pem)
            self._audit({"event":"certificate_revoked","serial":serial_number,
                "timestamp":int(time.time()),"crl_number":number})
        return {"revoked": True, "serial_number":serial_number, "crl_number":number}

    def status(self) -> dict[str, Any]:
        key, intermediate, root = self._load_chain()
        crl_number, crl_pem = self._current_crl(key, intermediate)
        pem = root.public_bytes(serialization.Encoding.PEM).decode("ascii")
        return {"ready": True, "root_certificate_pem": pem,
                "root_fingerprint_sha256": root.fingerprint(hashes.SHA256()).hex(),
                "intermediate_certificate_pem": intermediate.public_bytes(serialization.Encoding.PEM).decode("ascii"),
                "crl_pem": crl_pem.decode("ascii"), "crl_number": crl_number}

    def issue(self, csr_pem: str, expected_worker_id: str) -> dict[str, Any]:
        if not isinstance(expected_worker_id, str) or len(expected_worker_id) != WORKER_ID_LENGTH or any(c not in "0123456789abcdef" for c in expected_worker_id):
            raise SignerError("worker identity is invalid")
        if not isinstance(csr_pem, str) or len(csr_pem.encode("ascii", "strict")) > 12 * 1024:
            raise SignerError("CSR is invalid or too large")
        try:
            csr = x509.load_pem_x509_csr(csr_pem.encode("ascii"))
        except (ValueError, UnicodeError) as exc:
            raise SignerError("CSR is malformed") from exc
        if not csr.is_signature_valid or not isinstance(csr.public_key(), Ed25519PublicKey):
            raise SignerError("CSR signature or key type is invalid")
        if csr.subject.rfc4514_string() != f"CN={expected_worker_id}":
            raise SignerError("CSR subject does not match worker identity")
        if len(csr.extensions) != 1:
            raise SignerError("CSR contains unexpected extensions")
        san = csr.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        uris = san.get_values_for_type(x509.UniformResourceIdentifier)
        if uris != [f"urn:orinoco:worker:{expected_worker_id}"] or len(san) != 1:
            raise SignerError("CSR URI identity is invalid")
        key, intermediate, root = self._load_chain()
        now = datetime.now(timezone.utc)
        cert = (x509.CertificateBuilder()
            .subject_name(csr.subject).issuer_name(intermediate.subject)
            .public_key(csr.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=2))
            .not_valid_after(now + LEAF_LIFETIME)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.KeyUsage(digital_signature=True, content_commitment=False,
                key_encipherment=False, data_encipherment=False, key_agreement=False,
                key_cert_sign=False, crl_sign=False, encipher_only=None, decipher_only=None), critical=True)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CLIENT_AUTH]), critical=True)
            .add_extension(san, critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(key.public_key()), critical=False)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(csr.public_key()), critical=False)
            .sign(key, algorithm=None))
        leaf_pem = cert.public_bytes(serialization.Encoding.PEM)
        intermediate_pem = intermediate.public_bytes(serialization.Encoding.PEM)
        root_pem = root.public_bytes(serialization.Encoding.PEM)
        fingerprint = hashlib.sha256(cert.public_bytes(serialization.Encoding.DER)).hexdigest()
        self._audit({"event":"certificate_issued","serial":str(cert.serial_number),
            "fingerprint_sha256":fingerprint,"worker_id":expected_worker_id,
            "not_after":cert.not_valid_after_utc.isoformat(),"timestamp":int(time.time())})
        return {"worker_id":expected_worker_id,"serial_number":str(cert.serial_number),
            "fingerprint_sha256":fingerprint,"not_before":cert.not_valid_before_utc.isoformat(),
            "not_after":cert.not_valid_after_utc.isoformat(),
            "certificate_pem":(leaf_pem+intermediate_pem).decode("ascii"),
            "ca_certificate_pem":root_pem.decode("ascii")}

    def _audit(self, event: dict[str, Any]) -> None:
        self.audit_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        parent_info = self.audit_path.parent.lstat()
        if stat.S_ISLNK(parent_info.st_mode) or not stat.S_ISDIR(parent_info.st_mode) or parent_info.st_uid != os.geteuid() or parent_info.st_mode & 0o077:
            raise SignerError("audit directory must be a private signer-owned directory")
        fd = os.open(self.audit_path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
                raise SignerError("audit file must be a private signer-owned regular file")
            os.write(fd, (json.dumps(event, sort_keys=True, separators=(",", ":")) + "\n").encode())
            os.fsync(fd)
        finally:
            os.close(fd)

    def handle(self, peer_uid: int, request: dict[str, Any]) -> dict[str, Any]:
        if peer_uid != self.allowed_app_uid:
            raise SignerError("caller is not authorised")
        if not isinstance(request, dict) or set(request) - {"operation", "csr_pem", "worker_id", "serial_number"}:
            raise SignerError("request fields are not permitted")
        operation = request.get("operation")
        if operation == "status" and set(request) == {"operation"}:
            return {"ok": True, "result": self.status()}
        if operation == "issue_worker_certificate" and set(request) == {"operation", "csr_pem", "worker_id"}:
            return {"ok": True, "result": self.issue(request["csr_pem"], request["worker_id"])}
        if operation == "revoke_worker_certificate" and set(request) == {"operation", "serial_number"}:
            return {"ok": True, "result": self.revoke(request["serial_number"])}
        raise SignerError("operation is not permitted")


def serve(socket_path: Path, signer: IntermediateSigner, *, stop_event: threading.Event | None = None) -> None:
    socket_path = Path(socket_path)
    if not socket_path.is_absolute():
        raise ValueError("socket path must be absolute")
    socket_path.parent.mkdir(mode=0o750, parents=True, exist_ok=True)
    parent_info = socket_path.parent.lstat()
    if stat.S_ISLNK(parent_info.st_mode) or not stat.S_ISDIR(parent_info.st_mode) or parent_info.st_uid != os.geteuid() or parent_info.st_mode & 0o002:
        raise SignerError("signer socket directory must be a real signer-owned directory")
    if socket_path.exists() or socket_path.is_symlink():
        raise SignerError("refusing to replace an existing signer socket path")
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(str(socket_path))
    os.chmod(socket_path, 0o660)
    server.listen(8)
    server.settimeout(0.25)
    try:
        while stop_event is None or not stop_event.is_set():
            try:
                connection, _ = server.accept()
            except socket.timeout:
                continue
            with connection:
                connection.settimeout(3.0)
                credentials = connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
                _, uid, _ = __import__("struct").unpack("3i", credentials)
                data = bytearray()
                while len(data) <= MAX_REQUEST_BYTES:
                    chunk = connection.recv(min(4096, MAX_REQUEST_BYTES + 1 - len(data)))
                    if not chunk:
                        break
                    data.extend(chunk)
                    if b"\n" in chunk:
                        break
                if len(data) > MAX_REQUEST_BYTES or data.count(b"\n") != 1 or not data.endswith(b"\n"):
                    response = {"ok":False,"error":"invalid request framing"}
                else:
                    try:
                        request = json.loads(data.decode("utf-8"))
                        response = signer.handle(uid, request)
                    except (ValueError, UnicodeError, SignerError, KeyError, TypeError) as exc:
                        response = {"ok":False,"error":str(exc)[:160]}
                connection.sendall((json.dumps(response, separators=(",", ":"))+"\n").encode())
    finally:
        server.close()
        socket_path.unlink(missing_ok=True)
