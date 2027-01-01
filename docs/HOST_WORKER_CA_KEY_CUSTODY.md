# Host Worker CA custody, backup and recovery

## Architecture and release status

Orinoco and the Host Worker signer are separate trust and release components.

- The **offline root private key** is held by the operator on an offline workstation. It is never copied to the Orinoco host, application container, signer host or Orinoco application backup.
- The **online intermediate private key** is owned by the separately versioned signer service. Only the dedicated signer identity may read it. Orinoco communicates with the signer through its fixed local Unix-socket protocol and never receives a signing primitive or private key.
- The signer state includes the intermediate key and certificate, public root certificate, revocation ledger and signed CRL. It is not application data and must not be included in an Orinoco application backup.
- The Orinoco database contains Host Worker installation, host, enrolment and event records. It does not contain the signer private key. Pairing tokens are stored as hashes.
- Workers pin the offline root fingerprint during explicit pairing and validate their certificate chain against that pin.

The isolated signer and encrypted signer backup/restore implementation now exist as a separately versioned component. This does **not** mean production Host Worker enrolment is approved: end-to-end mTLS/revocation enforcement, rotation overlap, socket identity mapping and disposable Ubuntu 24.04 recovery/rollback acceptance remain separate release gates. Keep production enrolment disabled until those gates pass.

## Application backup boundary

Orinoco application backups are encrypted, authenticated `.oribak` archives. They contain the transaction-consistent application database, uploaded documents, session secret where locally stored, credential-encryption key where locally stored, and a manifest. They intentionally do not include:

- signer state directories or the online intermediate private key;
- the offline root private key;
- signer audit files, revocation ledger or CRL;
- Host Worker service units, socket files or host installation files.

Do not add signer paths or private trust material to the application backup allowlist. Application backup encryption is not a substitute for the separate signer backup.

The application database snapshot preserves Host Worker records and audit history. It does not itself prove that the external signer is available or that its CA/CRL state matches the restored records. After restoring an application backup, treat Host Worker service as unavailable until the signer is reachable and its public trust status, chain and revocation state have been checked. Never infer a healthy or usable pairing solely from a restored database status field.

New application backups also record the validated public offline-root certificate and SHA-256 fingerprint returned by the isolated signer status interface. If the signer is unavailable at backup time, the manifest records `status: unavailable`; it does not invent or reuse a trust identity. This public material supports later reconciliation but does not activate trust or replace the independent signer backup. Legacy backups without this field remain ordinary application backups and must leave Host Worker unavailable until trust is explicitly re-established.

Older application backups remain valid for ordinary Orinoco restore. They do not recreate a signer or trust root. Host Worker must remain unavailable/unpaired until its external trust state has been explicitly reconciled.

## Separate signer backup

Run the signer backup command on the signer host, as an operator authorised to access the signer state directory. Do not run it from the Orinoco web process or mount the signer state directory into the Orinoco container.

Create an encrypted backup:

```sh
orinoco-host-worker-signer-backup create \
  --state-dir /var/lib/orinoco-host-worker-signer \
  --output /absolute/secure/path/signer-backup.enc
```

The command prompts twice for a passphrase of at least 20 characters. The signer package uses Scrypt key derivation and AES-256-GCM authenticated encryption. The encrypted payload includes the intermediate private key, intermediate certificate, public root certificate, revocation ledger and signed CRL. It does not include the offline root private key.

Store the encrypted archive and its passphrase separately, with access restricted to authorised operators. Do not put the passphrase in the Orinoco host, application backup, source repository, command-line arguments or service environment.

Restore only into a new staging directory:

```sh
orinoco-host-worker-signer-backup restore \
  --backup /absolute/secure/path/signer-backup.enc \
  --staging-dir /absolute/path/signer-restore-staging
```

Restore authenticates and decrypts the archive, verifies file digests, key/certificate correspondence, root and intermediate constraints, signatures, CRL signature/freshness and agreement between the CRL and revocation ledger. It creates a private staging directory; it does not overwrite or activate the running signer state.

A successful staging restore is **not** activation approval. Review the restored identity and evidence, preserve the previous signer state for rollback, and activate only through a separately reviewed maintenance procedure. Never reactivate a revoked or suspected-compromised CA.

## Offline root custody

The offline root private key remains under the operator's offline key-management procedure. Its encrypted backup, passphrase and recovery material must remain outside the Orinoco and signer hosts. The signer needs only the public root certificate.

Root replacement or rotation is an explicit operator-led trust-bundle operation with a staged overlap. Do not generate a replacement root automatically during application restore, signer restore or application startup.

## Recovery and reconciliation checklist

1. Stop and isolate the affected service before recovery; preserve the current application database and signer state for investigation.
2. Restore the Orinoco application backup using the normal documented application restore procedure. Verify the application database and manifest.
3. Restore the signer archive to a new private staging directory on the signer host. Do not overwrite the active state.
4. Verify that the restored root fingerprint is the expected pinned identity, the intermediate chain is valid, and the CRL number, revocation ledger and certificate serial state agree.
5. Confirm the Orinoco service can reach only the authorised signer socket. Verify the actual host-visible UID/GID and peer-credential mapping; do not guess container user-namespace mappings.
6. Compare restored Orinoco host/worker records with the signer trust identity and revocation state. If records cannot be reconciled, leave Host Worker unavailable and require an explicit re-pair/recovery decision. Never silently mint a new trust root or claim a host is verified.
7. Activate signer state only after review, then run the documented health and disposable-worker acceptance checks. Keep the prior valid state available for rollback.
8. Record the operator, timestamps, fingerprints, CRL number, backup identifiers, checks performed and final outcome. Do not record private keys or passphrases.

## Outstanding acceptance gates

- Prove Orinoco's service identity cannot read the signer private key and unauthorised local users cannot connect to the signer socket.
- Verify worker-side enforcement of the latest signed CRL and immediate revocation behaviour.
- Test intermediate rotation overlap and reject retired/revoked chains.
- Measure and verify socket UID/GID and peer credentials on each supported deployment mode.
- Rehearse application restore plus independent signer recovery, reconciliation, activation and rollback on a disposable Ubuntu 24.04 environment.
- Prove a missing, stale or mismatched signer/CRL state leaves Host Worker unavailable and never causes silent key generation or false healthy status.

These gates are independent of ordinary beta application testing. A successful application backup or signer staging restore alone is not evidence that Host Worker is production-ready.
