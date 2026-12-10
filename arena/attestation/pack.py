from __future__ import annotations

import hashlib
import json
import secrets
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, ValidationError, model_validator

from arena.attestation.models import (
    AttestationSignature,
    TrustStore,
)
from arena.attestation.service import (
    _b64decode,
    _b64encode,
    _read_regular_file,
    _write_json_exclusive,
    load_private_key,
)
from arena.benchmark.case_loader import load_manifest
from arena.benchmark.snapshot import SNAPSHOT_MANIFEST_VERSION, PackSnapshot, snapshot_pack
from arena.core.errors import ArenaError
from arena.core.models import RunResult

PACK_RELEASE_PURPOSE = "pack-release/1"
_PACK_SIGNING_DOMAIN = b"ARENA-PACK-RELEASE-v1\0"


class PackReleasePayload(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, populate_by_name=True)

    schema_: str = Field(alias="schema", pattern=r"^arena\.pack-release/1$")
    statement_id: str = Field(min_length=16, max_length=64)
    pack_id: str = Field(min_length=1, max_length=120)
    pack_checksum: str = Field(pattern=r"^[0-9a-f]{64}$")
    snapshot_manifest_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    snapshot_manifest_version: int = Field(ge=1)
    pack_manifest_version: str = Field(min_length=1, max_length=120)
    case_ids: list[str] = Field(min_length=1, max_length=1024)
    published_date: str | None = None
    issued_at: AwareDatetime
    expires_at: AwareDatetime
    nonce: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$")
    key_id: str = Field(pattern=r"^[A-Za-z0-9._/-]{1,128}$")

    @model_validator(mode="after")
    def _valid_time_window(self) -> PackReleasePayload:
        if self.expires_at <= self.issued_at:
            raise ValueError("pack release expires_at must follow issued_at")
        if len(self.case_ids) != len(set(self.case_ids)):
            raise ValueError("pack release case_ids must be unique")
        return self


class PackReleaseEnvelope(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    payload: PackReleasePayload
    signature: AttestationSignature


@dataclass
class PackReleaseVerification:
    ok: bool
    pack_id: str | None = None
    pack_checksum: str | None = None
    release_sha256: str | None = None
    envelope_sha256: str | None = None
    key_id: str | None = None
    statement_id: str | None = None
    reasons: list[str] = field(default_factory=list)
    error: str | None = None
    envelope: PackReleaseEnvelope | None = field(default=None, repr=False)

    def model_dump(self) -> dict[str, object]:
        return {
            "ok": self.ok,
            "pack_id": self.pack_id,
            "pack_checksum": self.pack_checksum,
            "release_sha256": self.release_sha256,
            "envelope_sha256": self.envelope_sha256,
            "key_id": self.key_id,
            "statement_id": self.statement_id,
            "reasons": self.reasons,
            "error": self.error,
        }


def attest_pack(
    pack_dir: Path,
    private_key_path: Path,
    output_path: Path,
) -> PackReleasePayload:
    pack_root = pack_dir.resolve()
    output_absolute = output_path.resolve(strict=False)
    if output_absolute.is_relative_to(pack_root):
        raise ValueError("pack release output must be outside the signed pack")
    private_key, key_document = load_private_key(private_key_path)
    with snapshot_pack(pack_dir) as snapshot:
        if snapshot.stored_checksum != snapshot.checksum:
            raise ValueError("pack internal checksum is inconsistent")
        cases = snapshot.load_and_validate()
        manifest = load_manifest(snapshot.root)
        issued_at = datetime.now(UTC)
        payload = PackReleasePayload(
            schema="arena.pack-release/1",
            statement_id=str(uuid4()),
            pack_id=pack_dir.name,
            pack_checksum=snapshot.checksum,
            snapshot_manifest_digest=snapshot.manifest_digest,
            snapshot_manifest_version=SNAPSHOT_MANIFEST_VERSION,
            pack_manifest_version=manifest.version,
            case_ids=sorted(case.id for case in cases),
            published_date=manifest.published_date,
            issued_at=issued_at,
            expires_at=issued_at + timedelta(days=365),
            nonce=secrets.token_urlsafe(32),
            key_id=key_document.key_id,
        )
    envelope = PackReleaseEnvelope(
        payload=payload,
        signature=AttestationSignature(
            algorithm="Ed25519",
            encoding="base64url-nopad",
            value=_b64encode(private_key.sign(_pack_signing_input(payload))),
        ),
    )
    _write_json_exclusive(output_path, envelope.model_dump(mode="json", by_alias=True))
    return payload


def pack_release_envelope_sha256(envelope: PackReleaseEnvelope | dict[str, object]) -> str:
    document = (
        envelope.model_dump(mode="json", by_alias=True)
        if isinstance(envelope, PackReleaseEnvelope)
        else envelope
    )
    canonical = json.dumps(
        document,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def verify_pack_release(
    pack_dir: Path,
    release_path: Path,
    trust_store_path: Path,
    *,
    now: datetime | None = None,
) -> PackReleaseVerification:
    try:
        release_bytes = _read_regular_file(release_path, 4 * 1024 * 1024)
        envelope = PackReleaseEnvelope.model_validate_json(release_bytes)
    except (OSError, ValidationError, ValueError) as exc:
        verification = PackReleaseVerification(ok=False)
        verification.reasons.append("release_or_pack_invalid")
        verification.error = str(exc)
        return verification
    return _verify_pack_release_envelope(
        pack_dir,
        envelope,
        trust_store_path,
        release_sha256=hashlib.sha256(release_bytes).hexdigest(),
        now=now,
    )


def verify_pack_release_document(
    pack_dir: Path,
    document: dict[str, object],
    trust_store_path: Path,
    *,
    now: datetime | None = None,
) -> PackReleaseVerification:
    try:
        envelope = PackReleaseEnvelope.model_validate_json(json.dumps(document))
    except (ValidationError, ValueError) as exc:
        verification = PackReleaseVerification(ok=False)
        verification.reasons.append("release_or_pack_invalid")
        verification.error = str(exc)
        return verification
    return _verify_pack_release_envelope(pack_dir, envelope, trust_store_path, now=now)


def verify_pack_release_snapshot_document(
    snapshot: PackSnapshot,
    document: dict[str, object],
    trust_store_path: Path,
    *,
    now: datetime | None = None,
) -> PackReleaseVerification:
    try:
        envelope = PackReleaseEnvelope.model_validate_json(json.dumps(document))
        trust_store = TrustStore.model_validate_json(
            _read_regular_file(trust_store_path, 4 * 1024 * 1024, require_private=True)
        )
        current = _snapshot_release_fields(snapshot)
    except (ArenaError, OSError, ValidationError, ValueError) as exc:
        verification = PackReleaseVerification(ok=False)
        verification.reasons.append("release_or_pack_invalid")
        verification.error = str(exc)
        return verification
    return _verify_pack_release_values(envelope, trust_store, current, now=now)


def verify_recorded_pack_release(
    run: RunResult,
    trust_store_path: Path,
    *,
    now: datetime | None = None,
) -> PackReleaseVerification:
    verification = PackReleaseVerification(ok=False)
    document = run.metadata.pack_release_envelope
    if not isinstance(document, dict):
        verification.reasons.append("pack_release_envelope_missing")
        return verification
    try:
        envelope = PackReleaseEnvelope.model_validate_json(json.dumps(document))
        verification.envelope = envelope
        verification.envelope_sha256 = pack_release_envelope_sha256(envelope)
        if verification.envelope_sha256 != run.metadata.pack_release_envelope_sha256:
            verification.reasons.append("pack_release_envelope_digest_mismatch")
        trust_store = TrustStore.model_validate_json(
            _read_regular_file(trust_store_path, 4 * 1024 * 1024, require_private=True)
        )
    except (OSError, ValidationError, ValueError) as exc:
        verification.reasons.append("release_or_trust_store_invalid")
        verification.error = str(exc)
        return verification
    payload = envelope.payload
    verification.pack_id = payload.pack_id
    verification.pack_checksum = payload.pack_checksum
    verification.key_id = payload.key_id
    verification.statement_id = payload.statement_id
    recorded_pack_id = run.metadata.pack_id or run.benchmark_set
    if payload.pack_id != recorded_pack_id:
        verification.reasons.append("pack_id_mismatch")
    if payload.key_id != run.metadata.pack_release_key_id:
        verification.reasons.append("pack_release_key_id_mismatch")
    if verification.envelope_sha256 != run.metadata.pack_release_statement_sha256:
        verification.reasons.append("pack_release_statement_digest_mismatch")
    if run.metadata.pack_release_proof_required is not True:
        verification.reasons.append("pack_release_proof_not_required")
    if run.metadata.pack_release_proof_verified is not True:
        verification.reasons.append("pack_release_proof_not_verified")
    if payload.pack_checksum != run.metadata.pack_checksum:
        verification.reasons.append("pack_checksum_mismatch")
    if payload.snapshot_manifest_digest != run.metadata.snapshot_manifest_digest:
        verification.reasons.append("snapshot_manifest_digest_mismatch")
    if payload.snapshot_manifest_version != run.metadata.snapshot_manifest_version:
        verification.reasons.append("snapshot_manifest_version_mismatch")
    if payload.pack_manifest_version != run.metadata.benchmark_version:
        verification.reasons.append("pack_manifest_version_mismatch")
    if payload.case_ids != sorted({case.case_id for case in run.case_results}):
        verification.reasons.append("case_ids_mismatch")
    checked_at = now or datetime.now(UTC)
    if checked_at.tzinfo is None or checked_at.utcoffset() is None:
        verification.reasons.append("verifier_time_not_aware")
        checked_at = datetime.now(UTC)
    if payload.issued_at > checked_at or payload.expires_at < checked_at:
        verification.reasons.append("pack_release_expired_or_future_dated")
    keys = [key for key in trust_store.keys if key.key_id == payload.key_id]
    if len(keys) != 1:
        verification.reasons.append("publisher_key_not_trusted")
        return verification
    key = keys[0]
    if "pack_publisher" not in key.roles or PACK_RELEASE_PURPOSE not in key.purposes:
        verification.reasons.append("publisher_key_scope_invalid")
    if key.revoked_at is not None and checked_at >= key.revoked_at:
        verification.reasons.append("publisher_key_revoked")
    if key.not_before is not None and checked_at < key.not_before:
        verification.reasons.append("publisher_key_not_yet_valid")
    if key.not_after is not None and checked_at > key.not_after:
        verification.reasons.append("publisher_key_expired")
    try:
        public_bytes = _b64decode(key.public_key)
        if key.fingerprint != f"sha256:{hashlib.sha256(public_bytes).hexdigest()}":
            verification.reasons.append("publisher_key_fingerprint_mismatch")
        Ed25519PublicKey.from_public_bytes(public_bytes).verify(
            _b64decode(envelope.signature.value), _pack_signing_input(payload)
        )
    except (ValueError, InvalidSignature):
        verification.reasons.append("publisher_signature_invalid")
    verification.reasons = sorted(set(verification.reasons))
    verification.ok = not verification.reasons
    return verification


def _snapshot_release_fields(snapshot: PackSnapshot) -> dict[str, object]:
    snapshot.verify()
    if snapshot.stored_checksum != snapshot.checksum:
        raise ValueError("pack internal checksum is inconsistent")
    cases = snapshot.load_and_validate()
    manifest = load_manifest(snapshot.root)
    return {
        "pack_id": snapshot.source.name,
        "pack_checksum": snapshot.checksum,
        "snapshot_manifest_digest": snapshot.manifest_digest,
        "snapshot_manifest_version": SNAPSHOT_MANIFEST_VERSION,
        "pack_manifest_version": manifest.version,
        "published_date": manifest.published_date,
        "case_ids": sorted(case.id for case in cases),
    }


def _verify_pack_release_envelope(
    pack_dir: Path,
    envelope: PackReleaseEnvelope,
    trust_store_path: Path,
    *,
    release_sha256: str | None = None,
    now: datetime | None = None,
) -> PackReleaseVerification:
    try:
        trust_store = TrustStore.model_validate_json(
            _read_regular_file(trust_store_path, 4 * 1024 * 1024, require_private=True)
        )
        with snapshot_pack(pack_dir) as snapshot:
            current = _snapshot_release_fields(snapshot)
    except (ArenaError, OSError, ValidationError, ValueError) as exc:
        verification = PackReleaseVerification(ok=False)
        verification.reasons.append("release_or_pack_invalid")
        verification.error = str(exc)
        return verification
    verification = _verify_pack_release_values(envelope, trust_store, current, now=now)
    verification.release_sha256 = release_sha256
    return verification


def _verify_pack_release_values(
    envelope: PackReleaseEnvelope,
    trust_store: TrustStore,
    current: dict[str, object],
    *,
    now: datetime | None = None,
) -> PackReleaseVerification:
    verification = PackReleaseVerification(ok=False)
    verification.envelope = envelope
    verification.envelope_sha256 = pack_release_envelope_sha256(envelope)
    payload = envelope.payload
    verification.pack_id = payload.pack_id
    verification.pack_checksum = payload.pack_checksum
    verification.key_id = payload.key_id
    verification.statement_id = payload.statement_id
    for attribute, value in current.items():
        if getattr(payload, attribute) != value:
            verification.reasons.append(f"pack_{attribute}_mismatch")
    checked_at = now or datetime.now(UTC)
    if checked_at.tzinfo is None or checked_at.utcoffset() is None:
        verification.reasons.append("verifier_time_not_aware")
        checked_at = datetime.now(UTC)
    if payload.issued_at > checked_at or payload.expires_at < checked_at:
        verification.reasons.append("pack_release_expired_or_future_dated")
    keys = [key for key in trust_store.keys if key.key_id == payload.key_id]
    if len(keys) != 1:
        verification.reasons.append("publisher_key_not_trusted")
        verification.ok = False
        verification.reasons = sorted(set(verification.reasons))
        return verification
    key = keys[0]
    if "pack_publisher" not in key.roles or PACK_RELEASE_PURPOSE not in key.purposes:
        verification.reasons.append("publisher_key_scope_invalid")
    if key.revoked_at is not None and checked_at >= key.revoked_at:
        verification.reasons.append("publisher_key_revoked")
    if key.not_before is not None and checked_at < key.not_before:
        verification.reasons.append("publisher_key_not_yet_valid")
    if key.not_after is not None and checked_at > key.not_after:
        verification.reasons.append("publisher_key_expired")
    try:
        public_bytes = _b64decode(key.public_key)
        if key.fingerprint != f"sha256:{hashlib.sha256(public_bytes).hexdigest()}":
            verification.reasons.append("publisher_key_fingerprint_mismatch")
        public_key = Ed25519PublicKey.from_public_bytes(public_bytes)
        public_key.verify(
            _b64decode(envelope.signature.value),
            _pack_signing_input(payload),
        )
    except (ValueError, InvalidSignature):
        verification.reasons.append("publisher_signature_invalid")
    verification.reasons = sorted(set(verification.reasons))
    verification.ok = not verification.reasons
    return verification


def _pack_signing_input(payload: PackReleasePayload) -> bytes:
    canonical = json.dumps(
        payload.model_dump(mode="json", by_alias=True),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")
    return _PACK_SIGNING_DOMAIN + canonical
