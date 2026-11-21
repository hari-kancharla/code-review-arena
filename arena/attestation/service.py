from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import stat
import unicodedata
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    NoEncryption,
    PrivateFormat,
    PublicFormat,
)
from pydantic import ValidationError

from arena.attestation.models import (
    RUN_EVIDENCE_PURPOSE,
    AttestationEnvelope,
    AttestationSignature,
    PrivateKeyDocument,
    RunnerAttestation,
    TrustedKey,
    TrustStore,
)
from arena.core.limits import RUN_DOCUMENT_BYTES
from arena.core.models import RunResult
from arena.reports.bundle import (
    CHECKSUM_SCHEMA,
    CHECKSUMS_FILENAME,
    RUN_ATTESTATION_RELATIVE_PATH,
    verify_bundle,
)
from arena.reports.leaderboard import eligibility_reasons_from_run

_SIGNING_DOMAIN = b"ARENA-RUN-EVIDENCE-v1\0"
_MAX_RUN_DOCUMENT_BYTES = RUN_DOCUMENT_BYTES
_MAX_CHECKSUMS_BYTES = 32 * 1024 * 1024
_MAX_ATTESTATION_BYTES = 256 * 1024
_MAX_TRUST_STORE_BYTES = 4 * 1024 * 1024
_READ_CHUNK = 65536


@dataclass
class AttestationVerification:
    ok: bool
    assurance: str = "self_reported"
    key_id: str | None = None
    bundle_id: str | None = None
    statement_id: str | None = None
    reasons: list[str] = field(default_factory=list)
    error: str | None = None

    def model_dump(self) -> dict[str, object]:
        error = self.error
        if error and ("/" in error or "\\" in error):
            error = "verification failed"
        return {
            "ok": self.ok,
            "assurance": self.assurance,
            "official_verified": False,
            "key_id": self.key_id,
            "bundle_id": self.bundle_id,
            "statement_id": self.statement_id,
            "reasons": self.reasons,
            "error": error,
        }


def generate_runner_key(key_id: str) -> tuple[Ed25519PrivateKey, TrustedKey]:
    private_key = Ed25519PrivateKey.generate()
    public_key = private_key.public_key()
    public_bytes = public_key.public_bytes(Encoding.Raw, PublicFormat.Raw)
    trusted_key = TrustedKey(
        key_id=key_id,
        algorithm="Ed25519",
        fingerprint=f"sha256:{hashlib.sha256(public_bytes).hexdigest()}",
        public_key=_b64encode(public_bytes),
        roles=["runner"],
        purposes=[RUN_EVIDENCE_PURPOSE],
        not_before=datetime.now(UTC) - timedelta(minutes=5),
        not_after=datetime.now(UTC) + timedelta(days=365),
    )
    return private_key, trusted_key


def generate_publisher_key(key_id: str) -> tuple[Ed25519PrivateKey, TrustedKey]:
    private_key = Ed25519PrivateKey.generate()
    public_key = private_key.public_key()
    public_bytes = public_key.public_bytes(Encoding.Raw, PublicFormat.Raw)
    return private_key, TrustedKey(
        key_id=key_id,
        algorithm="Ed25519",
        fingerprint=f"sha256:{hashlib.sha256(public_bytes).hexdigest()}",
        public_key=_b64encode(public_bytes),
        roles=["pack_publisher"],
        purposes=["pack-release/1"],
        not_before=datetime.now(UTC) - timedelta(minutes=5),
        not_after=datetime.now(UTC) + timedelta(days=365),
    )


def write_private_key(path: Path, private_key: Ed25519PrivateKey, key_id: str) -> None:
    document = PrivateKeyDocument(
        schema="arena.attestation-private-key/1",
        key_id=key_id,
        algorithm="Ed25519",
        private_key=_b64encode(
            private_key.private_bytes(
                Encoding.Raw,
                PrivateFormat.Raw,
                NoEncryption(),
            )
        ),
    )
    _write_private(path, document.model_dump(mode="json", by_alias=True))


def write_trust_store(path: Path, keys: list[TrustedKey]) -> None:
    payload = TrustStore(
        schema="arena.attestation-trust/1",
        revision=1,
        keys=keys,
    ).model_dump(mode="json", by_alias=True)
    descriptor = os.open(
        path,
        os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0),
        0o600,
    )
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())


def attest_run(
    run_dir: Path,
    private_key_path: Path,
    *,
    expected_run: RunResult | None = None,
    expected_bundle_id: str | None = None,
) -> RunnerAttestation:
    run_path = run_dir / "run.json"
    run_bytes = _read_regular_file(run_path, _MAX_RUN_DOCUMENT_BYTES)
    run = RunResult.model_validate_json(run_bytes)
    if run.run_id != run_dir.name:
        raise ValueError("run directory name must match run.run_id")
    bundle = verify_bundle(run_dir)
    if not bundle.ok or bundle.schema != CHECKSUM_SCHEMA:
        raise ValueError("run must have a valid recursive evidence bundle before attestation")
    if expected_bundle_id is not None and bundle.bundle_id != expected_bundle_id:
        raise ValueError("run evidence bundle changed before attestation")
    if _read_regular_file(run_path, _MAX_RUN_DOCUMENT_BYTES) != run_bytes:
        raise ValueError("run document changed before attestation")
    if expected_run is not None and run_document_sha256(run) != run_document_sha256(expected_run):
        raise ValueError("run document changed before attestation")
    policy_reasons = eligibility_reasons_from_run(run)
    checksums_path = run_dir / CHECKSUMS_FILENAME
    checksums_bytes = _read_regular_file(checksums_path, _MAX_CHECKSUMS_BYTES)
    final_bundle = verify_bundle(run_dir)
    if not final_bundle.ok or final_bundle.bundle_id != bundle.bundle_id:
        raise ValueError("run evidence bundle changed before attestation")
    if _read_regular_file(run_path, _MAX_RUN_DOCUMENT_BYTES) != run_bytes:
        raise ValueError("run document changed before attestation")
    if _read_regular_file(checksums_path, _MAX_CHECKSUMS_BYTES) != checksums_bytes:
        raise ValueError("run checksums changed before attestation")
    private_key, private_document = load_private_key(private_key_path)
    issued_at = datetime.now(UTC)
    payload = RunnerAttestation(
        schema="arena.run-attestation/1",
        statement_id=str(uuid4()),
        run_id=run.run_id,
        run_document_sha256=run_document_sha256(run),
        bundle_id=bundle.bundle_id or "",
        checksums_sha256=hashlib.sha256(checksums_bytes).hexdigest(),
        artifact_count=bundle.artifact_count or 0,
        artifact_bytes=bundle.total_bytes or 0,
        issued_at=issued_at,
        expires_at=issued_at + timedelta(days=7),
        nonce=secrets.token_urlsafe(32),
        key_id=private_document.key_id,
        assurance="runner_attested",
        policy="arena-local-docker-run-evidence/1",
        test_semantics="candidate_influenced",
        model_identity_scope="declared_only",
        harness_version=metadata_version(),
        harness_git_commit=run.metadata.git_commit,
        harness_git_dirty=run.metadata.git_dirty,
        run_status=run.run_status,
        coverage_rate=run.coverage_rate,
        policy_eligible=not policy_reasons,
        policy_reasons=policy_reasons,
        pack_checksum=run.metadata.pack_checksum,
        pack_release_statement_sha256=run.metadata.pack_release_statement_sha256,
        pack_release_key_id=run.metadata.pack_release_key_id,
        pack_release_envelope_sha256=run.metadata.pack_release_envelope_sha256,
        pack_release_proof_required=run.metadata.pack_release_proof_required,
        pack_release_proof_verified=run.metadata.pack_release_proof_verified,
        snapshot_manifest_digest=run.metadata.snapshot_manifest_digest,
        reviewer_config_sha256=run.metadata.reviewer_config_sha256,
        execution_identity_verified=run.metadata.execution_identity_verified is True,
        pre_review_execution_backend=run.metadata.pre_review_execution_backend,
        pre_review_static_analysis_backend=run.metadata.pre_review_static_analysis_backend,
        pre_review_evidence_revealed=run.metadata.pre_review_evidence_revealed,
        static_analysis_backend=run.static_analysis_backend,
    )
    envelope = AttestationEnvelope(
        payload=payload,
        signature=AttestationSignature(
            algorithm="Ed25519",
            encoding="base64url-nopad",
            value=_b64encode(private_key.sign(_signing_input(payload))),
        ),
    )
    destination = run_dir / RUN_ATTESTATION_RELATIVE_PATH
    destination.parent.mkdir(parents=True, exist_ok=True)
    _write_json_exclusive(destination, envelope.model_dump(mode="json", by_alias=True))
    return payload


def verify_run_attestation(
    run_dir: Path,
    trust_store_path: Path,
    *,
    expected_run: RunResult | None = None,
    expected_bundle_id: str | None = None,
    now: datetime | None = None,
) -> AttestationVerification:
    verification = AttestationVerification(ok=False)
    run_path = run_dir / "run.json"
    try:
        run_bytes = _read_regular_file(run_path, _MAX_RUN_DOCUMENT_BYTES)
        run = RunResult.model_validate_json(run_bytes)
        bundle = verify_bundle(run_dir)
        verification.bundle_id = bundle.bundle_id
        if not bundle.ok or bundle.schema != CHECKSUM_SCHEMA:
            verification.reasons.append("artifact_bundle_invalid")
            verification.error = bundle.error or "recursive bundle verification failed"
            return verification
        if expected_bundle_id is not None and bundle.bundle_id != expected_bundle_id:
            verification.reasons.append("attested_bundle_mismatch")
        if _read_regular_file(run_path, _MAX_RUN_DOCUMENT_BYTES) != run_bytes:
            verification.reasons.append("run_document_changed_during_verification")
            return verification
        checksums_bytes = _read_regular_file(run_dir / CHECKSUMS_FILENAME, _MAX_CHECKSUMS_BYTES)
        final_bundle = verify_bundle(run_dir)
        if not final_bundle.ok or final_bundle.bundle_id != bundle.bundle_id:
            verification.reasons.append("artifact_bundle_changed_during_verification")
            return verification
        if _read_regular_file(run_path, _MAX_RUN_DOCUMENT_BYTES) != run_bytes:
            verification.reasons.append("run_document_changed_during_verification")
            return verification
        if (
            _read_regular_file(run_dir / CHECKSUMS_FILENAME, _MAX_CHECKSUMS_BYTES)
            != checksums_bytes
        ):
            verification.reasons.append("checksums_changed_during_verification")
            return verification
        attestation_path = run_dir / RUN_ATTESTATION_RELATIVE_PATH
        try:
            envelope = AttestationEnvelope.model_validate_json(
                _read_regular_file(attestation_path, _MAX_ATTESTATION_BYTES)
            )
        except FileNotFoundError:
            verification.reasons.append("runner_attestation_missing")
            return verification
        trust_store = TrustStore.model_validate_json(
            _read_regular_file(trust_store_path, _MAX_TRUST_STORE_BYTES, require_private=True)
        )
    except (OSError, ValidationError, ValueError) as exc:
        verification.reasons.append("attestation_or_trust_store_invalid")
        verification.error = str(exc)
        return verification
    payload = envelope.payload
    verification.key_id = payload.key_id
    verification.statement_id = payload.statement_id
    if run.run_id != run_dir.name:
        verification.reasons.append("run_directory_identity_mismatch")
    if payload.run_document_sha256 != run_document_sha256(run):
        verification.reasons.append("attested_run_document_mismatch")
    if expected_run is not None and run_document_sha256(expected_run) != run_document_sha256(run):
        verification.reasons.append("served_run_document_mismatch")
    matching_keys = [key for key in trust_store.keys if key.key_id == payload.key_id]
    if len(matching_keys) != 1:
        verification.reasons.append("runner_key_not_trusted")
        return verification
    key = matching_keys[0]
    checked_at = now or datetime.now(UTC)
    if checked_at.tzinfo is None or checked_at.utcoffset() is None:
        verification.reasons.append("verifier_time_not_aware")
        checked_at = datetime.now(UTC)
    if "runner" not in key.roles or RUN_EVIDENCE_PURPOSE not in key.purposes:
        verification.reasons.append("runner_key_scope_invalid")
    if key.revoked_at is not None and checked_at >= key.revoked_at:
        verification.reasons.append("runner_key_revoked")
    if key.not_before is not None and checked_at < key.not_before:
        verification.reasons.append("runner_key_not_yet_valid")
    if key.not_after is not None and checked_at > key.not_after:
        verification.reasons.append("runner_key_expired")
    if payload.issued_at > checked_at or payload.expires_at < checked_at:
        verification.reasons.append("attestation_expired_or_future_dated")
    if payload.bundle_id != bundle.bundle_id:
        verification.reasons.append("attested_bundle_mismatch")
    if payload.checksums_sha256 != hashlib.sha256(checksums_bytes).hexdigest():
        verification.reasons.append("checksums_document_mismatch")
    if (
        payload.artifact_count != bundle.artifact_count
        or payload.artifact_bytes != bundle.total_bytes
    ):
        verification.reasons.append("attested_artifact_inventory_mismatch")
    if payload.run_id != run.run_id:
        verification.reasons.append("attested_run_mismatch")
    if payload.harness_version != metadata_version():
        verification.reasons.append("attested_harness_version_mismatch")
    if payload.harness_git_commit != run.metadata.git_commit:
        verification.reasons.append("attested_harness_revision_mismatch")
    if payload.harness_git_dirty != run.metadata.git_dirty:
        verification.reasons.append("attested_harness_state_mismatch")
    if payload.run_status != run.run_status or payload.coverage_rate != run.coverage_rate:
        verification.reasons.append("attested_run_validity_mismatch")
    expected_policy_reasons = eligibility_reasons_from_run(run)
    if (
        payload.policy_eligible is not (not expected_policy_reasons)
        or payload.policy_reasons != expected_policy_reasons
    ):
        verification.reasons.append("attested_policy_result_mismatch")
    if payload.execution_identity_verified != (run.metadata.execution_identity_verified is True):
        verification.reasons.append("attested_execution_identity_mismatch")
    if (
        payload.pre_review_execution_backend != run.metadata.pre_review_execution_backend
        or payload.pre_review_static_analysis_backend
        != run.metadata.pre_review_static_analysis_backend
        or payload.pre_review_evidence_revealed != run.metadata.pre_review_evidence_revealed
    ):
        verification.reasons.append("attested_pre_review_evidence_mismatch")
    if payload.pack_checksum != run.metadata.pack_checksum:
        verification.reasons.append("attested_pack_mismatch")
    if (
        payload.pack_release_statement_sha256 != run.metadata.pack_release_statement_sha256
        or payload.pack_release_key_id != run.metadata.pack_release_key_id
        or payload.pack_release_envelope_sha256 != run.metadata.pack_release_envelope_sha256
        or payload.pack_release_proof_required != run.metadata.pack_release_proof_required
        or payload.pack_release_proof_verified != run.metadata.pack_release_proof_verified
    ):
        verification.reasons.append("attested_pack_release_mismatch")
    if payload.snapshot_manifest_digest != run.metadata.snapshot_manifest_digest:
        verification.reasons.append("attested_snapshot_mismatch")
    if payload.reviewer_config_sha256 != run.metadata.reviewer_config_sha256:
        verification.reasons.append("attested_reviewer_config_mismatch")
    if payload.static_analysis_backend != run.static_analysis_backend:
        verification.reasons.append("attested_static_analysis_backend_mismatch")
    try:
        public_bytes = _b64decode(key.public_key)
        if key.fingerprint != f"sha256:{hashlib.sha256(public_bytes).hexdigest()}":
            verification.reasons.append("runner_key_fingerprint_mismatch")
        public_key = Ed25519PublicKey.from_public_bytes(public_bytes)
        public_key.verify(
            _b64decode(envelope.signature.value),
            _signing_input(payload),
        )
    except (ValueError, InvalidSignature):
        verification.reasons.append("runner_signature_invalid")
    verification.reasons = sorted(set(verification.reasons))
    verification.ok = not verification.reasons
    verification.assurance = "runner_attested" if verification.ok else "self_reported"
    return verification


def run_document_sha256(run: RunResult) -> str:
    canonical = json.dumps(
        run.model_dump(mode="json"),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def metadata_version() -> str:
    from arena import __version__

    return __version__


def _signing_input(payload: RunnerAttestation) -> bytes:
    document = payload.model_dump(mode="json", by_alias=True)
    _require_nfc(document)
    canonical = json.dumps(
        document,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")
    return _SIGNING_DOMAIN + canonical


def _require_nfc(value: object) -> None:
    if isinstance(value, str) and unicodedata.normalize("NFC", value) != value:
        raise ValueError("signed strings must use NFC normalization")
    if isinstance(value, dict):
        for key, item in value.items():
            _require_nfc(key)
            _require_nfc(item)
    elif isinstance(value, list):
        for item in value:
            _require_nfc(item)


def _b64encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _b64decode(value: str) -> bytes:
    if not isinstance(value, str) or "=" in value:
        raise ValueError("non-canonical base64url")
    decoded = base64.b64decode(
        value + "=" * (-len(value) % 4),
        altchars=b"-_",
        validate=True,
    )
    if _b64encode(decoded) != value:
        raise ValueError("non-canonical base64url")
    return decoded


def _read_regular_file(path: Path, max_bytes: int, *, require_private: bool = False) -> bytes:
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    descriptor = os.open(path, flags)
    try:
        before = os.fstat(descriptor)
        if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
            raise ValueError(f"not a standalone regular file: {path}")
        if require_private and os.name == "posix" and stat.S_IMODE(before.st_mode) & 0o022:
            raise ValueError(f"trust store is writable by group or other users: {path}")
        if before.st_size > max_bytes:
            raise ValueError(f"file is too large: {path}")
        chunks: list[bytes] = []
        total = 0
        while True:
            chunk = os.read(descriptor, min(_READ_CHUNK, max_bytes - total + 1))
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                raise ValueError(f"file is too large: {path}")
            chunks.append(chunk)
        after = os.fstat(descriptor)
        if _file_identity(before) != _file_identity(after) or total != before.st_size:
            raise ValueError(f"file changed while reading: {path}")
        return b"".join(chunks)
    finally:
        os.close(descriptor)


def _file_identity(value: os.stat_result) -> tuple[int, int, int, int, int, int]:
    return (
        value.st_dev,
        value.st_ino,
        value.st_size,
        value.st_mtime_ns,
        stat.S_IFMT(value.st_mode),
        value.st_nlink,
    )


def _write_json_exclusive(path: Path, payload: dict[str, object]) -> None:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(path, flags, 0o600)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", closefd=False) as handle:
            json.dump(payload, handle, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
    finally:
        os.close(descriptor)


def load_private_key(path: Path) -> tuple[Ed25519PrivateKey, PrivateKeyDocument]:
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(path, flags)
    try:
        metadata = os.fstat(descriptor)
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
            raise ValueError("private key must be a standalone regular file")
        if os.name == "posix" and stat.S_IMODE(metadata.st_mode) & 0o077:
            raise ValueError("private key file must not be accessible by group or other users")
        if metadata.st_size > 4096:
            raise ValueError("private key document is too large")
        with os.fdopen(descriptor, "r", encoding="utf-8", closefd=False) as handle:
            raw = handle.read(4097)
    finally:
        os.close(descriptor)
    document = PrivateKeyDocument.model_validate_json(raw)
    return Ed25519PrivateKey.from_private_bytes(_b64decode(document.private_key)), document


def _write_private(path: Path, payload: dict[str, object]) -> None:
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2)
        handle.write("\n")
