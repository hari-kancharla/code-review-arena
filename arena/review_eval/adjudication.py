"""Explicit judgments of captured findings; localization is never a judgment."""

from __future__ import annotations

import hashlib
from collections import Counter
from copy import deepcopy
from datetime import date
from pathlib import Path
from typing import Annotated, Any, Literal, cast

from pydantic import Field, StringConstraints, model_validator

from arena.core import limits
from arena.core.models import Finding, IsoDate, _StrictExternal
from arena.review_eval.artifacts import digest, read_document
from arena.review_eval.models import ReviewDataset
from arena.reviewers.response_parser import parse_reviewer_output
from arena.scoring.metrics import wilson_interval

RUBRIC = "arena.review-adjudication/1"
_Text = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=limits.DESCRIPTION_LEN)
]
_Sha = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]


class FindingDecision(_StrictExternal):
    example_id: Annotated[str, StringConstraints(min_length=1, max_length=128)]
    finding_index: int = Field(ge=0, lt=limits.FINDINGS_PER_RESPONSE)
    finding_sha256: _Sha
    verdict: Literal["known_issue", "novel_issue", "false_positive", "duplicate", "uncertain"]
    issue_id: Annotated[str, StringConstraints(min_length=1, max_length=128)] | None = None
    duplicate_of: int | None = Field(default=None, ge=0, lt=limits.FINDINGS_PER_RESPONSE)
    rationale: _Text
    evidence: _Text

    @model_validator(mode="after")
    def _bindings(self) -> FindingDecision:
        if (self.verdict == "known_issue") != (self.issue_id is not None):
            raise ValueError("only known_issue decisions must name an issue_id")
        if (self.verdict == "duplicate") != (self.duplicate_of is not None):
            raise ValueError("only duplicate decisions must name duplicate_of")
        if self.duplicate_of == self.finding_index:
            raise ValueError("a finding cannot duplicate itself")
        return self


class Adjudication(_StrictExternal):
    schema_version: Literal["1"]
    rubric: Literal["arena.review-adjudication/1"]
    evaluation_sha256: _Sha
    dataset_sha256: _Sha
    assessor: _Text
    method: Literal["human_review", "published_labels", "model_assisted", "calibration", "pending"]
    assessed_at: IsoDate
    decisions: list[FindingDecision] = Field(max_length=100_000)

    @model_validator(mode="after")
    def _unique(self) -> Adjudication:
        keys = [(d.example_id, d.finding_index) for d in self.decisions]
        if len(set(keys)) != len(keys):
            raise ValueError("duplicate finding decision")
        if self.method == "pending" and any(d.verdict != "uncertain" for d in self.decisions):
            raise ValueError("pending adjudication cannot award finding credit")
        return self


def validate_evaluation(report: dict[str, Any]) -> dict[str, Any]:
    if report.get("schema") != "arena.review-quality-evaluation/2":
        raise ValueError(
            "expected a version 2 review evaluation; legacy localization scores cannot compare"
        )
    capture = cast(dict[str, Any], report["capture"])
    if digest(capture) != report.get("evidence_sha256"):
        raise ValueError("evaluation evidence digest mismatch")
    dataset = ReviewDataset.model_validate(capture["dataset_snapshot"])
    if digest(dataset.model_dump(mode="json")) != capture["dataset"]["sha256"]:
        raise ValueError("dataset snapshot digest mismatch")
    if [r["id"] for r in capture["results"]] != [e.id for e in dataset.examples]:
        raise ValueError("captured results must include every planned example exactly once")
    reviewer = capture["reviewer"]
    if not isinstance(reviewer["config"], dict):
        raise ValueError("reviewer configuration must be an object")
    if digest(reviewer["config"]) != reviewer["config_sha256"]:
        raise ValueError("reviewer configuration digest mismatch")
    if capture["scoring_policy"] != "arena.review-quality/2":
        raise ValueError("unsupported review scoring policy")
    if capture["context_policy"] != "blind-diff-and-head-files/1":
        raise ValueError("unsupported review context policy")
    for example, row in zip(dataset.examples, capture["results"], strict=True):
        expected_input = digest(
            {"diff": example.diff, "relevant_files": example.relevant_files, "stack": example.stack}
        )
        if row["input_sha256"] != expected_input:
            raise ValueError("review input digest mismatch")
        if row["status"] not in {"collected", "invalid", "unavailable"}:
            raise ValueError("unsupported review collection status")
        raw = row["raw_response"]
        if raw is not None and not isinstance(raw, str):
            raise ValueError("captured review response must be text or null")
        if row.get("reason") is not None and not isinstance(row["reason"], str):
            raise ValueError("review collection reason must be text or null")
        expected_response = (
            hashlib.sha256(raw.encode("utf-8")).hexdigest() if raw is not None else None
        )
        if expected_response != row["response_sha256"]:
            raise ValueError("review response digest mismatch")
        for finding in row["findings"]:
            Finding.model_validate(finding)
        if row["status"] == "collected":
            if raw is None or example.context_status != "available":
                raise ValueError("collected review must have an available context and response")
            from arena.core.models import CaseContext, ReviewerCaseMetadata
            from arena.reviewers.response_parser import known_paths_from_context

            context = CaseContext(
                case=ReviewerCaseMetadata(
                    id="validation",
                    title="",
                    category="",
                    severity="medium",
                    stack=example.stack,
                    description="",
                ),
                diff=example.diff,
                relevant_files=example.relevant_files,
            )
            parsed = parse_reviewer_output(
                raw,
                enable_repair=bool(reviewer["config"].get("enable_repair")),
                known_paths=known_paths_from_context(context),
            )
            if (
                parsed.result is None
                or parsed.status != row["parse_status"]
                or [f.model_dump(mode="json") for f in parsed.result.findings] != row["findings"]
            ):
                raise ValueError("captured findings do not match the captured response")
        elif row["findings"]:
            raise ValueError("unsuccessful collection cannot carry scored findings")
    return capture


def adjudication_template(report: dict[str, Any]) -> dict[str, Any]:
    capture = validate_evaluation(report)
    return Adjudication(
        schema_version="1",
        rubric="arena.review-adjudication/1",
        evaluation_sha256=report["evidence_sha256"],
        dataset_sha256=capture["dataset"]["sha256"],
        assessor="unassigned",
        method="pending",
        assessed_at=date.today().isoformat(),
        decisions=[
            FindingDecision(
                example_id=row["id"],
                finding_index=index,
                finding_sha256=digest(finding),
                verdict="uncertain",
                rationale="Pending review of the underlying defect.",
                evidence="Pending source or reproducer evidence.",
            )
            for row in capture["results"]
            for index, finding in enumerate(row["findings"])
        ],
    ).model_dump(mode="json")


def score_review_evaluation(
    report: dict[str, Any],
    judgments: Adjudication | dict[str, Any] | None = None,
) -> dict[str, Any]:
    capture = validate_evaluation(report)
    dataset = ReviewDataset.model_validate(capture["dataset_snapshot"])
    document = (
        judgments
        if judgments is None or isinstance(judgments, Adjudication)
        else Adjudication.model_validate(judgments)
    )
    decisions = {}
    if document is not None:
        if document.evaluation_sha256 != report["evidence_sha256"]:
            raise ValueError("adjudication belongs to different evaluation evidence")
        if document.dataset_sha256 != capture["dataset"]["sha256"]:
            raise ValueError("adjudication belongs to a different dataset")
        decisions = {(d.example_id, d.finding_index): d for d in document.decisions}
    available = {(r["id"], i) for r in capture["results"] for i, _ in enumerate(r["findings"])}
    if set(decisions) - available:
        raise ValueError("adjudication names a missing example or finding")
    rows = []
    for example, original in zip(dataset.examples, capture["results"], strict=True):
        row = deepcopy(original)
        reasons = []
        if row["status"] != "collected":
            reasons.append(row["status"])
        if row["parse_status"] != "exact":
            reasons.append("reviewer_output_not_exact")
        if example.label_status != "adjudicated":
            reasons.append("labels_uncertain")
        if capture["reviewer"].get("config_changed_during_run"):
            reasons.append("reviewer_config_changed_during_run")
        matched: set[str] = set()
        true_count = false_count = duplicate_count = uncertain_count = 0
        verdicts = []
        known_ids = {issue.id for issue in example.issues}
        for index, finding in enumerate(row["findings"]):
            decision = decisions.get((row["id"], index))
            if decision is None:
                uncertain_count += 1
                continue
            if decision.finding_sha256 != digest(finding):
                raise ValueError("adjudication finding digest mismatch")
            if decision.issue_id is not None and decision.issue_id not in known_ids:
                raise ValueError("adjudication names an unknown issue")
            if decision.verdict == "duplicate":
                assert decision.duplicate_of is not None
                target = decisions.get((row["id"], decision.duplicate_of))
                if target is None or target.verdict not in {"known_issue", "novel_issue"}:
                    raise ValueError(
                        "duplicate target must be an accepted finding in the same review"
                    )
            verdicts.append(decision.model_dump(mode="json"))
            if decision.verdict == "known_issue":
                if decision.issue_id in matched:
                    duplicate_count += 1
                else:
                    true_count += 1
                    matched.add(str(decision.issue_id))
            elif decision.verdict == "novel_issue":
                true_count += 1
                if example.clean_negative:
                    reasons.append("clean_label_conflicts_with_accepted_finding")
            elif decision.verdict == "false_positive":
                false_count += 1
            elif decision.verdict == "duplicate":
                duplicate_count += 1
            else:
                uncertain_count += 1
        if uncertain_count:
            reasons.append("findings_pending_adjudication")
        if document is not None and document.method in {"model_assisted", "calibration", "pending"}:
            reasons.append("adjudication_not_independently_verified")
        row.update(
            {
                "quality_eligible": not reasons,
                "eligibility_reasons": sorted(set(reasons)),
                "issue_count": len(example.issues),
                "clean_negative": example.clean_negative,
                "label_status": example.label_status,
                "matched_count": len(matched),
                "matched_issue_ids": sorted(matched),
                "false_negative_ids": sorted(known_ids - matched),
                "true_positive_count": true_count,
                "false_positive_count": false_count,
                "duplicate_count": duplicate_count,
                "uncertain_finding_count": uncertain_count,
                "decisions": verdicts,
            }
        )
        rows.append(row)
    complete = all(row["quality_eligible"] for row in rows)
    issue_total = sum(len(example.issues) for example in dataset.examples)
    matched_total = sum(r["matched_count"] for r in rows)
    true_total = sum(r["true_positive_count"] for r in rows)
    false_total = sum(r["false_positive_count"] for r in rows)
    duplicate_total = sum(r["duplicate_count"] for r in rows)
    predicted_total = sum(len(r["findings"]) for r in rows)
    clean = [r for r in rows if r["clean_negative"]]
    clean_complete = bool(clean) and all(r["quality_eligible"] for r in clean)
    alarms = sum(r["false_positive_count"] > 0 for r in clean)
    precision = true_total / predicted_total if complete and predicted_total else None
    recall = matched_total / issue_total if complete and issue_total else None
    updated = {
        **deepcopy(report),
        "results": rows,
        "quality_status": "complete" if complete else "incomplete",
        "adjudication": document.model_dump(mode="json") if document else None,
        "aggregate": {
            "attempted_examples": len(rows),
            "evaluated_examples": len(rows),
            "scored_examples": sum(r["quality_eligible"] for r in rows),
            "collected_examples": sum(r["status"] == "collected" for r in rows),
            "invalid_reviewer_outputs": sum(r["status"] == "invalid" for r in rows),
            "unavailable_examples": sum(r["status"] == "unavailable" for r in rows),
            "uncertain_examples": sum(e.label_status == "uncertain" for e in dataset.examples),
            "issue_total": issue_total,
            "matched_issue_total": matched_total,
            "predicted_finding_total": predicted_total,
            "true_positive_total": true_total,
            "false_positive_total": false_total,
            "duplicate_total": duplicate_total,
            "unadjudicated_finding_total": sum(r["uncertain_finding_count"] for r in rows),
            "issue_precision": precision,
            "issue_recall": recall,
            "issue_f1": (
                2 * precision * recall / (precision + recall)
                if precision is not None and recall is not None and precision + recall
                else 0.0
                if precision is not None and recall is not None
                else None
            ),
            "issue_precision_ci95": wilson_interval(true_total, predicted_total)
            if complete
            else None,
            "issue_recall_ci95": wilson_interval(matched_total, issue_total) if complete else None,
            "observed_adjudicated_precision": (
                true_total / (true_total + false_total + duplicate_total)
                if true_total + false_total + duplicate_total
                else None
            ),
            "clean_negative_count": len(clean),
            "clean_negative_completed_count": sum(r["quality_eligible"] for r in clean),
            "clean_negative_false_positive_count": alarms,
            "clean_negative_false_alarm_rate": alarms / len(clean) if clean_complete else None,
            "clean_negative_false_alarm_ci95": wilson_interval(alarms, len(clean))
            if clean_complete
            else None,
            "eligibility_reasons": dict(
                Counter(reason for row in rows for reason in row["eligibility_reasons"])
            ),
        },
    }
    return updated


def load_scored_evaluation(path: Path) -> dict[str, Any]:
    report = read_document(path)
    # Recompute from capture and bound judgments; stored headline scores are not authority.
    return score_review_evaluation(report, report.get("adjudication"))
