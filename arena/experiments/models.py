from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

ExperimentVisibility = Literal["private", "public"]
VariantRole = Literal["baseline", "candidate", "control", "ablation"]


class RequestModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ExperimentCreate(RequestModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=2_000)
    baseline_run_id: str = Field(min_length=1, max_length=256)
    visibility: ExperimentVisibility = "private"


class VariantCreate(RequestModel):
    name: str = Field(min_length=1, max_length=120)
    reviewer: str = Field(min_length=1, max_length=120)
    model: str | None = Field(default=None, max_length=200)
    reviewer_config_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    mode: Literal["review", "patch", "full"]
    role: VariantRole = "candidate"


class RunAttach(RequestModel):
    variant_id: str = Field(min_length=1, max_length=64)
    run_id: str = Field(min_length=1, max_length=256)
    trial_index: int = Field(ge=0, le=100_000)


class BaselineSet(RequestModel):
    run_id: str = Field(min_length=1, max_length=256)


class ExperimentVariant(BaseModel):
    id: str
    experiment_id: str
    name: str
    reviewer: str
    model: str | None
    reviewer_config_sha256: str | None
    mode: str
    role: VariantRole
    created_at: datetime


class ExperimentRunMembership(BaseModel):
    experiment_id: str
    variant_id: str
    run_id: str
    trial_index: int
    protocol_eligible: bool
    protocol_reasons: list[str]
    trust_eligible: bool
    attestation_ok: bool | None
    created_at: datetime


class AggregateMetric(BaseModel):
    name: str
    mean: float | None
    standard_deviation: float | None
    numerator: int | None = None
    denominator: int | None = None
    ci_low: float | None = None
    ci_high: float | None = None


class VariantAggregate(BaseModel):
    variant: ExperimentVariant
    run_count: int
    comparable_run_count: int
    policy_eligible_run_count: int
    runner_attested_run_count: int
    attempted_validated_case_rate: float | None
    validated_case_rate_delta_vs_baseline: float | None
    paired_trial_count: int
    paired_discordant_case_count: int
    paired_validation_p_value: float | None
    total_cost: float
    total_latency_ms: int
    metrics: list[AggregateMetric]


class ExperimentSummary(BaseModel):
    id: str
    name: str
    description: str
    benchmark_set: str
    pack_checksum: str | None
    snapshot_manifest_digest: str | None
    protocol_digest: str
    visibility: ExperimentVisibility
    baseline_variant_id: str | None
    baseline_run_id: str | None
    created_at: datetime
    variant_count: int
    run_count: int


class ExperimentDetail(ExperimentSummary):
    variants: list[ExperimentVariant]
    runs: list[ExperimentRunMembership]
    aggregates: list[VariantAggregate]
