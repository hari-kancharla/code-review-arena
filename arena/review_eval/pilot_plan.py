"""Validate a frozen pilot's complete trial population before loading captures."""

from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, StrictInt, StringConstraints, model_validator

from arena.core.models import _StrictExternal
from arena.review_eval.artifacts import digest, read_document
from arena.review_eval.runner import CONTEXT_POLICY, SCORING_POLICY
from arena.security.paths import SafeCaseId

_Sha = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]
_Name = Annotated[str, StringConstraints(min_length=1, max_length=6000)]
_Trial = Annotated[StrictInt, Field(ge=1, le=10)]
_Arm = Literal["baseline", "candidate"]


class _Reviewer(_StrictExternal):
    name: _Name
    model: _Name | None
    config_sha256: _Sha


class _Step(_StrictExternal):
    trial: _Trial
    example_id: SafeCaseId
    order: list[_Arm] = Field(min_length=2, max_length=2)


class _Plan(_StrictExternal):
    schema_version: Literal["arena.review-pilot-plan/1"] = Field(alias="schema")
    dataset_sha256: _Sha
    example_ids: list[SafeCaseId] = Field(min_length=1, max_length=100)
    trials: _Trial
    seed: StrictInt
    planned_calls: StrictInt
    reviewers: list[_Reviewer] = Field(min_length=2, max_length=2)
    scoring_policy: Literal["arena.review-quality/2"]
    context_policy: Literal["blind-diff-and-head-files/1"]
    schedule: list[_Step] = Field(min_length=1, max_length=1000)

    @model_validator(mode="after")
    def _population(self) -> "_Plan":
        if len(set(self.example_ids)) != len(self.example_ids):
            raise ValueError("pilot example ids must be unique")
        expected = {
            (trial, example) for trial in range(1, self.trials + 1) for example in self.example_ids
        }
        actual = {(step.trial, step.example_id) for step in self.schedule}
        if (
            actual != expected
            or len(self.schedule) != len(expected)
            or any(set(step.order) != {"baseline", "candidate"} for step in self.schedule)
            or self.planned_calls != 2 * len(expected)
        ):
            raise ValueError("pilot schedule must retain every planned review exactly once")
        if self.scoring_policy != SCORING_POLICY or self.context_policy != CONTEXT_POLICY:
            raise ValueError("unsupported pilot policy")
        return self


def validate_pilot_plan(plan: object) -> None:
    try:
        _Plan.model_validate(plan)
    except ValueError as exc:
        raise ValueError("invalid frozen pilot plan") from exc


def read_pilot_plan(directory: Path) -> dict:
    path = directory / "plan.json"
    if path.is_symlink():
        raise ValueError("pilot plan cannot be a symlink")
    saved = read_document(path)
    plan = saved.get("plan")
    if digest(plan) != saved.get("sha256"):
        raise ValueError("pilot plan digest or schema mismatch")
    validate_pilot_plan(plan)
    return saved
