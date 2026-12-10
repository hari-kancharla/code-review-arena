"""Replay captured responses by content, never interpreting a missing capture as approval."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, StringConstraints, model_validator

from arena.core.models import CaseContext, ReviewerResponse, _StrictExternal
from arena.review_eval.artifacts import digest, read_document
from arena.review_eval.runner import input_digest
from arena.reviewers.base import BaseReviewer
from arena.reviewers.response_parser import (
    known_paths_from_context,
    parse_reviewer_output,
    response_from_outcome,
)


class ReplayRecord(_StrictExternal):
    input_sha256: Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]
    raw_response: Annotated[str, StringConstraints(max_length=4 * 1024 * 1024)] | None


class ReplayArchive(_StrictExternal):
    schema_version: Literal["1"]
    reviewer: Annotated[str, StringConstraints(min_length=1, max_length=128)]
    source_ref: Annotated[str, StringConstraints(min_length=1, max_length=512)]
    coverage: Literal["complete", "published_findings_only"]
    records: list[ReplayRecord] = Field(min_length=1, max_length=10_000)

    @model_validator(mode="after")
    def _unique(self) -> ReplayArchive:
        if len({r.input_sha256 for r in self.records}) != len(self.records):
            raise ValueError("duplicate replay input digest")
        return self


class ReplayReviewer(BaseReviewer):
    name = "replay"
    oracle_reachable = False
    metadata_revealed = False
    test_output_revealed = False

    def __init__(self, path: Path) -> None:
        self.archive = ReplayArchive.model_validate(read_document(path))
        self.model = self.archive.reviewer
        self._sha = digest(self.archive.model_dump(mode="json"))
        self._records = {r.input_sha256: r.raw_response for r in self.archive.records}

    def safe_config(self) -> dict[str, object]:
        return {
            "measurement_kind": "replay",
            "archive_sha256": self._sha,
            "source_ref": self.archive.source_ref,
            "coverage": self.archive.coverage,
        }

    def review(self, context: CaseContext) -> ReviewerResponse:
        raw = self._records.get(input_digest(context))
        if raw is None:
            raise ReviewUnavailable("no review captured for this input")
        outcome = parse_reviewer_output(
            raw, enable_repair=False, known_paths=known_paths_from_context(context)
        )
        return response_from_outcome(outcome, raw=raw, latency_ms=0)


class ReviewUnavailable(Exception):
    """The capture does not establish whether a reviewer completed this PR."""
