from __future__ import annotations

from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, StringConstraints, model_validator

from arena.core import limits
from arena.core.models import IsoDate, Severity, _StrictExternal
from arena.review_eval.artifacts import read_document
from arena.security.paths import SafeCaseId, SafeFilePath

_ReviewText = Annotated[str, StringConstraints(min_length=1, max_length=limits.DESCRIPTION_LEN)]
_Diff = Annotated[str, StringConstraints(min_length=1, max_length=limits.DIFF_BYTES)]
_FileText = Annotated[str, StringConstraints(max_length=limits.PACK_FILE_BYTES)]
_IssueId = Annotated[str, StringConstraints(min_length=1, max_length=limits.IDENTIFIER_LEN)]
_SourceRef = Annotated[str, StringConstraints(min_length=1, max_length=limits.UPSTREAM_REF_LEN)]


class LabelProvenance(_StrictExternal):
    adjudicator: Annotated[str, StringConstraints(min_length=1, max_length=limits.IDENTIFIER_LEN)]
    adjudicated_at: IsoDate
    method: Literal[
        "human_adjudicated", "dual_review_consensus", "security_advisory", "published_benchmark"
    ]
    source_ref: _SourceRef


class ReviewIssue(_StrictExternal):
    id: _IssueId
    file: SafeFilePath
    line_start: int = Field(ge=1, le=limits.LINE_NUMBER_MAX)
    line_end: int = Field(ge=1, le=limits.LINE_NUMBER_MAX)
    summary: _ReviewText
    severity: Severity

    @model_validator(mode="after")
    def _valid_range(self) -> ReviewIssue:
        if self.line_end < self.line_start:
            raise ValueError("issue line_end cannot precede line_start")
        return self


class ReviewExample(_StrictExternal):
    id: SafeCaseId
    repository: Annotated[str, StringConstraints(min_length=1, max_length=limits.UPSTREAM_REF_LEN)]
    pull_request: int = Field(ge=1, le=10_000_000)
    base_revision: _SourceRef
    head_revision: _SourceRef
    title: Annotated[str, StringConstraints(min_length=1, max_length=limits.TITLE_LEN)]
    stack: list[
        Annotated[str, StringConstraints(min_length=1, max_length=limits.IDENTIFIER_LEN)]
    ] = Field(min_length=1, max_length=limits.STACK_ENTRIES)
    diff: _Diff
    relevant_files: dict[SafeFilePath, _FileText] = Field(max_length=limits.SNAPSHOT_MAX_FILES)
    context_status: Literal["available", "unavailable"] = "available"
    context_error: _ReviewText | None = None
    omitted_files: list[_SourceRef] = Field(
        default_factory=list, max_length=limits.OMITTED_FILE_COUNT
    )
    issues: list[ReviewIssue] = Field(max_length=limits.FINDINGS_PER_RESPONSE)
    clean_negative: bool = False
    label_status: Literal["adjudicated", "uncertain"] = "adjudicated"
    label_provenance: LabelProvenance

    @model_validator(mode="after")
    def _valid_labels(self) -> ReviewExample:
        if self.context_status == "available" and (not self.relevant_files or self.context_error):
            raise ValueError("available review context needs files and no context_error")
        if self.context_status == "unavailable" and not self.context_error:
            raise ValueError("unavailable review context must record a context_error")
        if len({issue.id for issue in self.issues}) != len(self.issues):
            raise ValueError("issue ids must be unique within a pull request")
        if self.clean_negative and self.issues:
            raise ValueError("a clean negative cannot contain issue labels")
        if self.label_status == "adjudicated" and not self.issues and not self.clean_negative:
            raise ValueError("an adjudicated example must contain an issue or be a clean negative")
        if any(issue.file not in self.relevant_files for issue in self.issues):
            raise ValueError("every issue file must be present in relevant_files")
        return self


class ReviewDataset(_StrictExternal):
    schema_version: Literal["1"]
    examples: list[ReviewExample] = Field(min_length=1, max_length=10_000)

    @model_validator(mode="after")
    def _unique_examples(self) -> ReviewDataset:
        if len({example.id for example in self.examples}) != len(self.examples):
            raise ValueError("review example ids must be unique")
        identities = {(e.repository.casefold(), e.pull_request) for e in self.examples}
        if len(identities) != len(self.examples):
            raise ValueError("the same pull request cannot appear under multiple ids or revisions")
        return self


def load_review_dataset(path: Path) -> ReviewDataset:
    return ReviewDataset.model_validate(read_document(path))
