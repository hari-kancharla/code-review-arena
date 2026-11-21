from __future__ import annotations

from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

RUN_EVIDENCE_SCHEMA = "arena.run-attestation/1"
TRUST_STORE_SCHEMA = "arena.attestation-trust/1"
RUN_EVIDENCE_PURPOSE = "run-evidence/1"


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, populate_by_name=True)


class AttestationSignature(StrictModel):
    algorithm: Literal["Ed25519"]
    encoding: Literal["base64url-nopad"]
    value: str = Field(min_length=86, max_length=86)


class RunnerAttestation(StrictModel):
    schema_: Literal["arena.run-attestation/1"] = Field(alias="schema")
    statement_id: str = Field(min_length=16, max_length=64)
    run_id: str = Field(min_length=1, max_length=256)
    run_document_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    bundle_id: str = Field(pattern=r"^[0-9a-f]{64}$")
    checksums_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    artifact_count: int = Field(ge=1)
    artifact_bytes: int = Field(ge=0)
    issued_at: AwareDatetime
    expires_at: AwareDatetime
    nonce: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$")
    key_id: str = Field(pattern=r"^[A-Za-z0-9._/-]{1,128}$")
    assurance: Literal["runner_attested"]
    policy: Literal["arena-local-docker-run-evidence/1"]
    test_semantics: Literal["candidate_influenced"]
    model_identity_scope: Literal["declared_only"]
    harness_version: str = Field(min_length=1, max_length=64)
    harness_git_commit: str | None = Field(default=None, max_length=128)
    harness_git_dirty: bool | None
    run_status: Literal["complete", "partial", "invalid", "failed", "cancelled", "legacy"]
    coverage_rate: float = Field(ge=0, le=1)
    policy_eligible: bool
    policy_reasons: list[str] = Field(max_length=128)
    pack_checksum: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    pack_release_statement_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    pack_release_key_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9._/-]{1,128}$")
    pack_release_envelope_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    pack_release_proof_required: bool = False
    pack_release_proof_verified: bool = False
    snapshot_manifest_digest: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    reviewer_config_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    execution_identity_verified: bool
    pre_review_execution_backend: Literal["none", "trusted-local", "docker"] = "none"
    pre_review_static_analysis_backend: Literal["none", "trusted-local", "docker"] = "none"
    pre_review_evidence_revealed: bool = False
    static_analysis_backend: Literal["none", "trusted-local", "docker"]

    @model_validator(mode="after")
    def _valid_time_window(self) -> RunnerAttestation:
        if self.expires_at <= self.issued_at:
            raise ValueError("attestation expires_at must follow issued_at")
        if any(len(reason) > 128 for reason in self.policy_reasons):
            raise ValueError("attestation policy reason is too long")
        if self.policy_eligible is not (not self.policy_reasons):
            raise ValueError("policy_eligible must agree with policy_reasons")
        if bool(self.pack_release_statement_sha256) != bool(self.pack_release_key_id):
            raise ValueError("pack release statement and key id must be provided together")
        if self.pack_release_envelope_sha256 and not self.pack_release_statement_sha256:
            raise ValueError("pack release envelope digest requires statement metadata")
        return self


class AttestationEnvelope(StrictModel):
    payload: RunnerAttestation
    signature: AttestationSignature


class TrustedKey(StrictModel):
    key_id: str = Field(pattern=r"^[A-Za-z0-9._/-]{1,128}$")
    algorithm: Literal["Ed25519"]
    fingerprint: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    public_key: str = Field(min_length=43, max_length=43)
    roles: list[Literal["pack_publisher", "runner", "verifier"]] = Field(min_length=1)
    purposes: list[str] = Field(min_length=1)
    not_before: AwareDatetime | None = None
    not_after: AwareDatetime | None = None
    revoked_at: AwareDatetime | None = None

    @model_validator(mode="after")
    def _valid_time_window(self) -> TrustedKey:
        if self.not_before is not None and self.not_after is not None:
            if self.not_after <= self.not_before:
                raise ValueError("trusted key not_after must follow not_before")
        return self


class PrivateKeyDocument(StrictModel):
    schema_: Literal["arena.attestation-private-key/1"] = Field(alias="schema")
    key_id: str = Field(pattern=r"^[A-Za-z0-9._/-]{1,128}$")
    algorithm: Literal["Ed25519"]
    private_key: str = Field(min_length=43, max_length=43)


class TrustStore(StrictModel):
    schema_: Literal["arena.attestation-trust/1"] = Field(alias="schema")
    revision: int = Field(ge=1)
    keys: list[TrustedKey] = Field(min_length=1)
