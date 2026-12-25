"""Pure, fail-closed protocol primitives for Host Worker pairing.

These helpers do not open sockets, issue certificates, persist enrolment state,
or execute host operations. Production pairing must supply durable atomic storage,
mutual TLS, administrator authorisation and a reviewed certificate issuer.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from collections.abc import Mapping
from typing import Any

PROTOCOL_VERSION = 1
PAIRING_TOKEN_BYTES = 32
MAX_REQUEST_TTL_SECONDS = 30
MAX_CLOCK_SKEW_SECONDS = 60
MAX_ARGUMENT_BYTES = 4096
MAX_REQUEST_ID_LENGTH = 32

# Exact operation names and exact argument keys. Values are intentionally empty
# for operations with no caller-controlled arguments.
_OPERATION_ARGUMENT_KEYS: dict[str, frozenset[str]] = {
    "worker.status": frozenset(),
    "host.facts": frozenset(),
    "wings.status": frozenset(),
    "worker.self_check": frozenset(),
}


class ProtocolValidationError(ValueError):
    """A protocol value failed strict validation."""


def create_pairing_token() -> tuple[str, str]:
    """Return a one-time token and its SHA-256 verifier.

    The caller must persist only the verifier, bind it to installation/tenant/
    host/protocol/expiry, and consume it atomically. This function does not
    implement storage or token lifecycle.
    """
    token = secrets.token_urlsafe(PAIRING_TOKEN_BYTES)
    verifier = hashlib.sha256(token.encode("ascii")).hexdigest()
    return token, verifier


def verify_pairing_token(token: str, verifier: str) -> bool:
    """Constant-time compare a supplied token with a well-formed verifier."""
    if not isinstance(token, str) or not isinstance(verifier, str):
        return False
    if not token.isascii() or len(token) > 128 or len(verifier) != 64:
        return False
    if any(char not in "0123456789abcdef" for char in verifier):
        return False
    candidate = hashlib.sha256(token.encode("utf-8")).hexdigest()
    return hmac.compare_digest(candidate, verifier)


def create_request_id() -> str:
    """Create a 128-bit random URL-safe request identifier."""
    return secrets.token_hex(16)


def _strict_int(value: object, field: str, *, minimum: int = 0) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ProtocolValidationError(f"{field} must be an integer >= {minimum}.")
    return value


def validate_request_envelope(
    envelope: Mapping[str, Any],
    *,
    expected_worker_id: str,
    expected_installation_id: str,
    expected_host_id: str,
    previous_sequence: int,
    now: int | None = None,
) -> dict[str, Any]:
    """Validate an exact, bounded, read-only request envelope.

    The caller must atomically persist request IDs and sequence numbers before
    dispatch. This pure validator cannot itself prevent races or replay.
    """
    if not isinstance(envelope, Mapping):
        raise ProtocolValidationError("Request must be an object.")

    required = {
        "protocol_version", "worker_id", "installation_id", "host_id",
        "request_id", "sequence", "issued_at", "expires_at",
        "operation_id", "arguments",
    }
    if set(envelope) != required:
        raise ProtocolValidationError("Request fields do not match the protocol schema.")

    if _strict_int(envelope["protocol_version"], "protocol_version", minimum=1) != PROTOCOL_VERSION:
        raise ProtocolValidationError("Unsupported protocol version.")

    for field, expected in (
        ("worker_id", expected_worker_id),
        ("installation_id", expected_installation_id),
        ("host_id", expected_host_id),
    ):
        if not isinstance(expected, str) or not expected or len(expected) > 128 or not expected.isascii():
            raise ProtocolValidationError(f"Expected {field} is invalid.")
        value = envelope[field]
        if not isinstance(value, str) or not value or len(value) > 128 or not value.isascii():
            raise ProtocolValidationError(f"{field} is invalid.")
        if not hmac.compare_digest(value, expected):
            raise ProtocolValidationError(f"{field} does not match the authenticated identity.")

    request_id = envelope["request_id"]
    if (
        not isinstance(request_id, str)
        or len(request_id) != MAX_REQUEST_ID_LENGTH
        or any(char not in "0123456789abcdef" for char in request_id)
    ):
        raise ProtocolValidationError("request_id must be a 128-bit lowercase hexadecimal value.")

    sequence = _strict_int(envelope["sequence"], "sequence", minimum=1)
    previous = _strict_int(previous_sequence, "previous_sequence", minimum=0)
    if sequence != previous + 1:
        raise ProtocolValidationError("Request sequence is not the next expected value.")

    current = int(time.time()) if now is None else _strict_int(now, "now", minimum=0)
    issued_at = _strict_int(envelope["issued_at"], "issued_at", minimum=0)
    expires_at = _strict_int(envelope["expires_at"], "expires_at", minimum=0)
    if issued_at > current + MAX_CLOCK_SKEW_SECONDS:
        raise ProtocolValidationError("Request issue time is too far in the future.")
    if issued_at < current - MAX_REQUEST_TTL_SECONDS - MAX_CLOCK_SKEW_SECONDS:
        raise ProtocolValidationError("Request issue time is too old.")
    if expires_at <= current or expires_at <= issued_at:
        raise ProtocolValidationError("Request has expired or has an invalid expiry.")
    if expires_at - issued_at > MAX_REQUEST_TTL_SECONDS:
        raise ProtocolValidationError("Request lifetime exceeds the protocol limit.")

    operation = envelope["operation_id"]
    if not isinstance(operation, str) or operation not in _OPERATION_ARGUMENT_KEYS:
        raise ProtocolValidationError("Operation is not allowlisted.")

    arguments = envelope["arguments"]
    if not isinstance(arguments, Mapping) or set(arguments) != _OPERATION_ARGUMENT_KEYS[operation]:
        raise ProtocolValidationError("Operation arguments do not match the exact schema.")
    if len(repr(dict(arguments)).encode("utf-8")) > MAX_ARGUMENT_BYTES:
        raise ProtocolValidationError("Operation arguments exceed the size limit.")

    # Return a shallow copy; callers must treat it as validated data, not an
    # authorisation decision. Dispatch still requires live staff/host checks.
    return dict(envelope)


def validate_pairing_context(
    *,
    token: str,
    verifier: str,
    installation_id: str,
    expected_installation_id: str,
    tenant_id: str,
    expected_tenant_id: str,
    host_id: str,
    expected_host_id: str,
    protocol_version: int,
    expires_at: int,
    now: int | None = None,
) -> bool:
    """Validate token plus immutable enrolment bindings and expiry.

    Atomic single-use consumption and rate limiting belong to the server store.
    """
    current = int(time.time()) if now is None else _strict_int(now, "now", minimum=0)
    if not verify_pairing_token(token, verifier):
        return False
    if (
        isinstance(protocol_version, bool)
        or not isinstance(protocol_version, int)
        or protocol_version != PROTOCOL_VERSION
    ):
        return False
    if isinstance(expires_at, bool) or not isinstance(expires_at, int) or expires_at <= current:
        return False
    pairs = (
        (installation_id, expected_installation_id),
        (tenant_id, expected_tenant_id),
        (host_id, expected_host_id),
    )
    return all(
        isinstance(actual, str)
        and isinstance(expected, str)
        and bool(actual)
        and len(actual) <= 128
        and len(expected) <= 128
        and actual.isascii()
        and expected.isascii()
        and hmac.compare_digest(actual, expected)
        for actual, expected in pairs
    )
