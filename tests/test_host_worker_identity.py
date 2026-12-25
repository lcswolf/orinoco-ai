from __future__ import annotations

import stat

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import serialization

from orinoco_host_worker.identity import (
    WorkerIdentityError,
    prepare_worker_identity,
)


def test_identity_is_stable_and_private_key_never_leaves_state_dir(tmp_path):
    state = tmp_path / "worker-state"
    state.mkdir(mode=0o700)
    first = prepare_worker_identity(state)
    key_path = state / "worker-identity-ed25519.pem"
    original_key = key_path.read_bytes()
    second = prepare_worker_identity(state)

    assert first.worker_id == second.worker_id
    assert first.csr_pem == second.csr_pem
    assert key_path.read_bytes() == original_key
    assert stat.S_IMODE(key_path.stat().st_mode) == 0o600
    assert b"PRIVATE KEY" not in first.csr_pem
    csr = x509.load_pem_x509_csr(first.csr_pem)
    assert csr.is_signature_valid
    assert csr.subject.get_attributes_for_oid(x509.NameOID.COMMON_NAME)[0].value == first.worker_id
    san = csr.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    assert san.get_values_for_type(x509.UniformResourceIdentifier) == [
        f"urn:orinoco:worker:{first.worker_id}"
    ]


def test_identity_rejects_group_or_world_accessible_state_directory(tmp_path):
    state = tmp_path / "worker-state"
    state.mkdir(mode=0o755)
    state.chmod(0o755)
    with pytest.raises(WorkerIdentityError, match="group or other"):
        prepare_worker_identity(state)


def test_identity_rejects_symlinked_state_directory(tmp_path):
    real = tmp_path / "real"
    real.mkdir(mode=0o700)
    link = tmp_path / "linked"
    link.symlink_to(real, target_is_directory=True)
    with pytest.raises(WorkerIdentityError, match="symlinks"):
        prepare_worker_identity(link)


def test_identity_rejects_symlinked_private_key(tmp_path):
    state = tmp_path / "worker-state"
    state.mkdir(mode=0o700)
    target = tmp_path / "elsewhere.pem"
    target.write_text("not a key")
    (state / "worker-identity-ed25519.pem").symlink_to(target)
    with pytest.raises(WorkerIdentityError, match="symlink"):
        prepare_worker_identity(state)


def test_prepare_pairing_cli_prints_only_public_identity_request(tmp_path, capsys):
    from orinoco_host_worker.worker import main

    state = tmp_path / "worker-state"
    state.mkdir(mode=0o700)
    assert main(["--state-dir", str(state), "--prepare-pairing"]) == 0
    output = capsys.readouterr().out
    assert "Worker ID:" in output
    assert "BEGIN CERTIFICATE REQUEST" in output
    assert "PRIVATE KEY" not in output
    assert (state / "worker-identity-ed25519.pem").exists()


def test_identity_rejects_hard_linked_private_key(tmp_path):
    state = tmp_path / "worker-state"
    state.mkdir(mode=0o700)
    prepare_worker_identity(state)
    key_path = state / "worker-identity-ed25519.pem"
    second_link = tmp_path / "linked-key.pem"
    second_link.hardlink_to(key_path)

    with pytest.raises(WorkerIdentityError, match="private regular file"):
        prepare_worker_identity(state)
