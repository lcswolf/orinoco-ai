from __future__ import annotations

import copy

import pytest

from orinoco_host_worker.protocol import (
    ProtocolValidationError,
    create_pairing_token,
    create_request_id,
    validate_pairing_context,
    validate_request_envelope,
    verify_pairing_token,
)


def _request(**overrides):
    value = {
        "protocol_version": 1,
        "worker_id": "worker-a",
        "installation_id": "install-a",
        "host_id": "host-a",
        "request_id": "0123456789abcdef0123456789abcdef",
        "sequence": 1,
        "issued_at": 1000,
        "expires_at": 1020,
        "operation_id": "worker.status",
        "arguments": {},
    }
    value.update(overrides)
    return value


def test_pairing_token_is_random_and_only_verifier_is_needed_for_check():
    token, verifier = create_pairing_token()
    other, other_verifier = create_pairing_token()
    assert token != other
    assert len(verifier) == 64
    assert verify_pairing_token(token, verifier)
    assert not verify_pairing_token(other, verifier)
    assert not verify_pairing_token(token, other_verifier)


def test_pairing_verification_rejects_malformed_inputs():
    assert not verify_pairing_token(None, "0" * 64)
    assert not verify_pairing_token("token", "z" * 64)
    assert not verify_pairing_token("x" * 129, "0" * 64)
    assert not verify_pairing_token("bad-\\ud800-token", "0" * 64)


def test_pairing_context_requires_all_immutable_bindings_and_fresh_token():
    token, verifier = create_pairing_token()
    assert validate_pairing_context(
        token=token, verifier=verifier,
        installation_id="install-a", expected_installation_id="install-a",
        tenant_id="tenant-a", expected_tenant_id="tenant-a",
        host_id="host-a", expected_host_id="host-a",
        protocol_version=1, expires_at=1100, now=1000,
    )
    assert not validate_pairing_context(
        token=token, verifier=verifier,
        installation_id="install-a", expected_installation_id="install-b",
        tenant_id="tenant-a", expected_tenant_id="tenant-a",
        host_id="host-a", expected_host_id="host-a",
        protocol_version=1, expires_at=1100, now=1000,
    )
    assert not validate_pairing_context(
        token=token, verifier=verifier,
        installation_id="install-a", expected_installation_id="install-a",
        tenant_id="tenant-a", expected_tenant_id="tenant-a",
        host_id="host-a", expected_host_id="host-a",
        protocol_version=1, expires_at=1000, now=1000,
    )


def test_request_id_is_128_bit_lowercase_hex():
    value = create_request_id()
    assert len(value) == 32
    int(value, 16)


def test_valid_read_only_request_envelope_is_accepted():
    result = validate_request_envelope(
        _request(), expected_worker_id="worker-a",
        expected_installation_id="install-a", expected_host_id="host-a",
        previous_sequence=0, now=1005,
    )
    assert result["operation_id"] == "worker.status"


@pytest.mark.parametrize("field,value", [
    ("worker_id", "worker-b"),
    ("installation_id", "install-b"),
    ("host_id", "host-b"),
    ("protocol_version", 2),
    ("request_id", "not-a-request-id"),
    ("sequence", 2),
    ("issued_at", 900),
    ("expires_at", 1000),
    ("operation_id", "worker.run_shell"),
    ("arguments", {"command": "id"}),
])
def test_request_envelope_rejects_identity_replay_time_and_operation_mismatch(field, value):
    with pytest.raises(ProtocolValidationError):
        validate_request_envelope(
            _request(**{field: value}), expected_worker_id="worker-a",
            expected_installation_id="install-a", expected_host_id="host-a",
            previous_sequence=0, now=1005,
        )


def test_request_envelope_rejects_extra_or_missing_fields():
    value = _request()
    value["extra"] = "ignored?"
    with pytest.raises(ProtocolValidationError):
        validate_request_envelope(
            value, expected_worker_id="worker-a",
            expected_installation_id="install-a", expected_host_id="host-a",
            previous_sequence=0, now=1005,
        )
    value = _request()
    del value["arguments"]
    with pytest.raises(ProtocolValidationError):
        validate_request_envelope(
            value, expected_worker_id="worker-a",
            expected_installation_id="install-a", expected_host_id="host-a",
            previous_sequence=0, now=1005,
        )


def test_request_envelope_rejects_boolean_integer_fields():
    with pytest.raises(ProtocolValidationError):
        validate_request_envelope(
            _request(sequence=True), expected_worker_id="worker-a",
            expected_installation_id="install-a", expected_host_id="host-a",
            previous_sequence=0, now=1005,
        )


def test_request_envelope_rejects_future_issue_and_long_lifetime():
    for override in ({"issued_at": 2000, "expires_at": 2020},
                     {"issued_at": 1000, "expires_at": 1031}):
        with pytest.raises(ProtocolValidationError):
            validate_request_envelope(
                _request(**override), expected_worker_id="worker-a",
                expected_installation_id="install-a", expected_host_id="host-a",
                previous_sequence=0, now=1005,
            )


def test_request_envelope_does_not_mutate_caller_data():
    value = _request()
    original = copy.deepcopy(value)
    validate_request_envelope(
        value, expected_worker_id="worker-a",
        expected_installation_id="install-a", expected_host_id="host-a",
        previous_sequence=0, now=1005,
    )
    assert value == original
@pytest.mark.parametrize("expected", [None, 1, "", "x" * 129])
def test_request_envelope_rejects_malformed_authenticated_identity(expected):
    with pytest.raises(ProtocolValidationError):
        validate_request_envelope(
            _request(), expected_worker_id=expected,
            expected_installation_id="install-a", expected_host_id="host-a",
            previous_sequence=0, now=1005,
        )


@pytest.mark.parametrize("expiry", [True, "1100", None, 1000])
def test_pairing_context_rejects_malformed_or_expired_expiry(expiry):
    token, verifier = create_pairing_token()
    assert not validate_pairing_context(
        token=token, verifier=verifier,
        installation_id="install-a", expected_installation_id="install-a",
        tenant_id="tenant-a", expected_tenant_id="tenant-a",
        host_id="host-a", expected_host_id="host-a",
        protocol_version=1, expires_at=expiry, now=1000,
    )
@pytest.mark.parametrize("identity_field,expected_field", [
    ("worker_id", "expected_worker_id"),
    ("installation_id", "expected_installation_id"),
    ("host_id", "expected_host_id"),
])
def test_request_envelope_rejects_non_ascii_identity(identity_field, expected_field):
    request = _request(**{identity_field: "worker-☃"})
    expected = {
        "expected_worker_id": "worker-a",
        "expected_installation_id": "install-a",
        "expected_host_id": "host-a",
    }
    expected[expected_field] = "worker-☃"
    with pytest.raises(ProtocolValidationError):
        validate_request_envelope(
            request, **expected, previous_sequence=0, now=1005
        )


def test_pairing_context_rejects_non_ascii_identity_binding():
    token, verifier = create_pairing_token()
    assert not validate_pairing_context(
        token=token, verifier=verifier,
        installation_id="install-☃", expected_installation_id="install-☃",
        tenant_id="tenant-a", expected_tenant_id="tenant-a",
        host_id="host-a", expected_host_id="host-a",
        protocol_version=1, expires_at=1100, now=1000,
    )
@pytest.mark.parametrize("version", [True, 1.0, "1", None])
def test_pairing_context_requires_integer_protocol_version(version):
    token, verifier = create_pairing_token()
    assert not validate_pairing_context(
        token=token, verifier=verifier,
        installation_id="install-a", expected_installation_id="install-a",
        tenant_id="tenant-a", expected_tenant_id="tenant-a",
        host_id="host-a", expected_host_id="host-a",
        protocol_version=version, expires_at=1100, now=1000,
    )
