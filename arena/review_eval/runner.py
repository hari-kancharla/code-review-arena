"""Collect blind reviews, preserving evidence before any finding is judged."""

from __future__ import annotations

import hashlib
import secrets
import time
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from arena.core import limits
from arena.core.models import CaseContext, ReviewerCaseMetadata, ReviewerResponse
from arena.review_eval.adjudication import score_review_evaluation
from arena.review_eval.artifacts import digest, write_document
from arena.review_eval.models import ReviewDataset, ReviewExample, load_review_dataset
from arena.reviewers.base import BaseReviewer
from arena.reviewers.response_parser import known_paths_from_context, parse_reviewer_output

SCORING_POLICY = "arena.review-quality/2"
CONTEXT_POLICY = "blind-diff-and-head-files/1"


def context_for(example: ReviewExample, nonce: str) -> CaseContext:
    opaque = "opaque-" + hashlib.sha256(f"{nonce}:{example.id}".encode()).hexdigest()[:24]
    return CaseContext(
        case=ReviewerCaseMetadata(
            id=opaque,
            title="Pull request review",
            category="correctness",
            severity="medium",
            stack=list(example.stack),
            description="",
        ),
        reviewer_case_id=opaque,
        diff=example.diff,
        relevant_files=dict(example.relevant_files),
    )


def input_digest(context: CaseContext) -> str:
    return digest(
        {
            "diff": context.diff,
            "relevant_files": context.relevant_files,
            "stack": context.case.stack,
        }
    )


def collect_example(example: ReviewExample, reviewer: BaseReviewer, nonce: str) -> dict[str, Any]:
    context = context_for(example, nonce)
    row: dict[str, Any] = {
        "id": example.id,
        "input_sha256": input_digest(context),
        "status": "unavailable",
        "parse_status": "invalid",
        "findings": [],
        "raw_response": None,
        "response_sha256": None,
        "latency_ms": None,
        "reason": None,
    }
    if example.context_status == "unavailable":
        row["reason"] = example.context_error
        return row
    sizes = [len(text.encode("utf-8")) for text in example.relevant_files.values()]
    if (
        len(sizes) > limits.RELEVANT_FILE_COUNT
        or any(n > limits.RELEVANT_FILE_BYTES for n in sizes)
        or sum(sizes) > limits.RELEVANT_FILES_TOTAL_BYTES
    ):
        row["reason"] = "review_context_exceeds_limits"
        return row
    started = time.perf_counter()
    try:
        response = reviewer.review(context)
    except Exception as exc:  # noqa: BLE001 - a failed reviewer is a recorded attempt.
        from arena.review_eval.replay import ReviewUnavailable

        row.update(
            status="unavailable" if isinstance(exc, ReviewUnavailable) else "invalid",
            reason=f"reviewer_exception:{type(exc).__name__}",
            latency_ms=round((time.perf_counter() - started) * 1000),
        )
        return row
    if not isinstance(response, ReviewerResponse):
        row.update(status="invalid", reason="invalid_reviewer_response_type")
        return row
    raw = response.raw_response
    if len(raw.encode("utf-8")) > limits.RAW_RESPONSE_BYTES:
        row.update(status="invalid", reason="reviewer_output_too_large")
        return row
    valid = response.parsed_response is not None and not response.invalid_output
    reason = response.parse_error_summary or "reviewer_output_unparseable"
    if valid:
        parsed = parse_reviewer_output(
            raw,
            enable_repair=bool(reviewer.safe_config().get("enable_repair")),
            known_paths=known_paths_from_context(context),
        )
        if (
            parsed.result is None
            or parsed.status != response.parse_status
            or parsed.result != response.parsed_response
        ):
            valid = False
            reason = "reviewer_parse_evidence_inconsistent"
    row.update(
        status="collected" if valid else "invalid",
        reason=None if valid else reason,
        raw_response=raw,
        response_sha256=hashlib.sha256(raw.encode("utf-8")).hexdigest(),
        parse_status=response.parse_status,
        parse_evidence={
            "actions": response.parse_actions,
            "dropped_finding_count": response.dropped_finding_count,
            "error": response.parse_error_summary,
        },
        latency_ms=round((time.perf_counter() - started) * 1000),
        findings=(
            [f.model_dump(mode="json") for f in response.parsed_response.findings]
            if valid and response.parsed_response is not None
            else []
        ),
        proposed_patch=response.parsed_response.proposed_patch
        if response.parsed_response is not None
        else None,
        repair_status="not_measured",
    )
    return row


def new_capture(
    dataset: ReviewDataset,
    reviewer: BaseReviewer,
    *,
    trial: int = 1,
    plan_sha256: str | None = None,
) -> dict[str, Any]:
    config = deepcopy(reviewer.safe_config())
    return {
        "dataset_snapshot": dataset.model_dump(mode="json"),
        "dataset": {
            "sha256": digest(dataset.model_dump(mode="json")),
            "example_count": len(dataset.examples),
        },
        "reviewer": {
            "name": reviewer.name,
            "model": reviewer.model,
            "config": config,
            "config_sha256": digest(config),
            "oracle_reachable": reviewer.oracle_reachable,
            "metadata_revealed": reviewer.metadata_revealed,
            "test_output_revealed": reviewer.test_output_revealed,
        },
        "context_policy": CONTEXT_POLICY,
        "scoring_policy": SCORING_POLICY,
        "trial": trial,
        "plan_sha256": plan_sha256,
        "created_at": datetime.now(UTC).isoformat(),
        "results": [],
    }


def finish_evaluation(capture: dict[str, Any]) -> dict[str, Any]:
    oracle = capture["reviewer"]["oracle_reachable"]
    report = {
        "schema": "arena.review-quality-evaluation/2",
        "capture": capture,
        "evidence_sha256": digest(capture),
        "dataset": capture["dataset"],
        "reviewer": capture["reviewer"],
        "scoring_policy": SCORING_POLICY,
        "status": (
            "pilot_reviewer_oracle_reachable"
            if oracle is True
            else "pilot_reviewer_boundary_unknown"
            if oracle is None
            else "pilot_requires_external_replication"
        ),
        "limitations": [
            "Adjudication provenance is a declaration, not independent authentication.",
            "Finding correctness requires explicit adjudication; line overlap awards no credit.",
            "Public PRs may have appeared in model training data.",
            "No test execution or repair verification is performed by this review-quality pilot.",
            "Intervals describe this sample; repeated trials are not independent PRs.",
        ],
    }
    return score_review_evaluation(report)


def run_review_evaluation(
    dataset_path: Path, reviewer: BaseReviewer, *, output_path: Path | None = None
) -> dict[str, Any]:
    dataset = load_review_dataset(dataset_path)
    capture = new_capture(dataset, reviewer)
    nonce = secrets.token_urlsafe(24)
    capture["results"] = [collect_example(e, reviewer, nonce) for e in dataset.examples]
    capture["reviewer"]["config_changed_during_run"] = (
        digest(reviewer.safe_config()) != capture["reviewer"]["config_sha256"]
    )
    report = finish_evaluation(capture)
    if output_path is not None:
        write_document(output_path, report)
    return report
