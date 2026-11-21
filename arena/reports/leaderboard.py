"""Run report aggregation."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import TypedDict

from arena.core.models import ExecutionBackend, RunResult
from arena.reports.json_report import read_json_report
from arena.scoring.deterministic_scorer import aggregate_deterministic_metrics


class LeaderboardRow(TypedDict):
    reviewer: str
    model: str
    score: float
    bugs_found: str
    false_positives: int
    cost: float
    latency_ms: int
    run_id: str
    mode: str
    completed_at: str
    metric_value: float | None
    # Wilson 95% CI, present only for validated_case_rate / deterministic_pass_rate.
    metric_ci: tuple[float, float] | None
    pack: str
    pack_checksum: str | None
    pack_snapshot_digest: str | None
    reviewer_config_sha256: str | None
    evaluation_scope: str | None


def load_runs(runs_dir: Path) -> list[RunResult]:
    paths = sorted(runs_dir.glob("*/run.json"))
    return [read_json_report(path) for path in paths]


def completed_timestamp(value: datetime) -> float:
    normalized = value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
    return normalized.timestamp()


def run_integrity_admissible(*, schema_version: int, run_status: str) -> bool:
    """The trust floor shared by every consumer that publishes run results.

    A run below this floor is not a measurement at all: either it predates the v2
    schema, or the harness itself stamped it non-complete (a tampered pack, a run
    that produced nothing, or one that needed execution it never got). Unlike the
    comparability rules in ``eligibility_from_fields``, this floor is absolute --
    ``--include-unverified`` relaxes comparability, never integrity. Report
    builders share it so a run the leaderboard refuses to rank can never be
    promoted into a published artifact instead.
    """
    return schema_version == 2 and run_status == "complete"


def eligibility_reasons(
    *,
    schema_version: int,
    run_status: str,
    execution_backend: str,
    static_analysis_backend: ExecutionBackend = "none",
    coverage_rate: float,
    pack_digest_externally_verified: bool,
    non_exact_output_used: bool | None = None,
    reviewer_oracle_reachable: bool | None = None,
    metadata_assisted: bool | None = None,
    test_assisted: bool | None = None,
    pre_review_evidence_revealed: bool = False,
    snapshot_integrity_verified: bool | None = None,
    snapshot_manifest_digest: str | None = None,
    pack_checksum: str | None = None,
    pack_release_statement_sha256: str | None = None,
    pack_release_key_id: str | None = None,
    pack_release_proof_required: bool = False,
    pack_release_proof_present: bool = False,
    pack_release_proof_verified: bool = False,
    execution_identity_verified: bool = False,
    reviewer_config_sha256: str | None = None,
    reviewer_containerized: bool = False,
    reviewer_image_id: str | None = None,
    reviewer_image_digest: str | None = None,
    evaluation_scope: str | None = None,
    include_unverified: bool = False,
) -> list[str]:
    integrity_reasons: list[str] = []
    if schema_version < 2:
        integrity_reasons.append("legacy_schema")
    elif schema_version > 2:
        integrity_reasons.append("unsupported_schema")
    if run_status != "complete":
        integrity_reasons.append("run_not_complete")
    if integrity_reasons:
        return integrity_reasons
    if evaluation_scope != "full-pack":
        # A focused case is a useful product gate, but it is not a population
        # measurement and must never be mixed into a full-pack leaderboard.
        return ["evaluation_scope_not_full_pack"]
    if include_unverified:
        return []
    reasons: list[str] = []
    if execution_backend != "docker":
        reasons.append("execution_not_docker")
    if static_analysis_backend == "trusted-local":
        reasons.append("static_analysis_not_docker")
    elif static_analysis_backend not in {"none", "docker"}:
        reasons.append("static_analysis_backend_unknown")
    if coverage_rate != 1.0:
        reasons.append("incomplete_coverage")
    if pack_digest_externally_verified is not True:
        reasons.append("pack_digest_not_externally_verified")
    if not pack_checksum:
        reasons.append("pack_checksum_missing")
    if pack_digest_externally_verified is True and (
        not pack_release_statement_sha256
        or not pack_release_key_id
        or (
            pack_release_proof_required
            and (not pack_release_proof_present or not pack_release_proof_verified)
        )
    ):
        reasons.append("pack_release_proof_missing")
    if snapshot_integrity_verified is not True:
        reasons.append("snapshot_integrity_not_verified")
    if not snapshot_manifest_digest:
        reasons.append("snapshot_manifest_missing")
    if execution_identity_verified is not True:
        reasons.append("execution_image_identity_unverified")
    if not reviewer_config_sha256:
        reasons.append("reviewer_config_identity_missing")
    if reviewer_containerized and reviewer_image_id is None and reviewer_image_digest is None:
        reasons.append("reviewer_image_identity_missing")
    if non_exact_output_used is not False:
        reasons.append("reviewer_output_not_exact")
    if reviewer_oracle_reachable is not False:
        reasons.append("reviewer_oracle_reachable_or_unknown")
    if metadata_assisted is not False:
        reasons.append("reviewer_metadata_revealed_or_unknown")
    if test_assisted is not False:
        reasons.append("reviewer_test_output_revealed_or_unknown")
    if pre_review_evidence_revealed:
        reasons.append("pre_review_evidence_revealed")
    return reasons


def eligibility_from_fields(
    *,
    schema_version: int,
    run_status: str,
    execution_backend: str,
    static_analysis_backend: ExecutionBackend = "none",
    coverage_rate: float,
    pack_digest_externally_verified: bool,
    non_exact_output_used: bool | None = None,
    reviewer_oracle_reachable: bool | None = None,
    metadata_assisted: bool | None = None,
    test_assisted: bool | None = None,
    pre_review_evidence_revealed: bool = False,
    snapshot_integrity_verified: bool | None = None,
    snapshot_manifest_digest: str | None = None,
    pack_checksum: str | None = None,
    pack_release_statement_sha256: str | None = None,
    pack_release_key_id: str | None = None,
    pack_release_proof_required: bool = False,
    pack_release_proof_present: bool = False,
    pack_release_proof_verified: bool = False,
    execution_identity_verified: bool = False,
    reviewer_config_sha256: str | None = None,
    reviewer_containerized: bool = False,
    reviewer_image_id: str | None = None,
    reviewer_image_digest: str | None = None,
    evaluation_scope: str | None = None,
    include_unverified: bool = False,
) -> bool:
    """The single leaderboard-eligibility policy, in terms of plain fields."""
    return not eligibility_reasons(
        schema_version=schema_version,
        run_status=run_status,
        execution_backend=execution_backend,
        static_analysis_backend=static_analysis_backend,
        coverage_rate=coverage_rate,
        pack_digest_externally_verified=pack_digest_externally_verified,
        non_exact_output_used=non_exact_output_used,
        reviewer_oracle_reachable=reviewer_oracle_reachable,
        metadata_assisted=metadata_assisted,
        test_assisted=test_assisted,
        pre_review_evidence_revealed=pre_review_evidence_revealed,
        snapshot_integrity_verified=snapshot_integrity_verified,
        snapshot_manifest_digest=snapshot_manifest_digest,
        pack_checksum=pack_checksum,
        pack_release_statement_sha256=pack_release_statement_sha256,
        pack_release_key_id=pack_release_key_id,
        pack_release_proof_required=pack_release_proof_required,
        pack_release_proof_present=pack_release_proof_present,
        pack_release_proof_verified=pack_release_proof_verified,
        execution_identity_verified=execution_identity_verified,
        reviewer_config_sha256=reviewer_config_sha256,
        reviewer_containerized=reviewer_containerized,
        reviewer_image_id=reviewer_image_id,
        reviewer_image_digest=reviewer_image_digest,
        evaluation_scope=evaluation_scope,
        include_unverified=include_unverified,
    )


def eligibility_reasons_from_run(run: RunResult, *, include_unverified: bool = False) -> list[str]:
    reasons = eligibility_reasons(
        schema_version=run.schema_version,
        run_status=run.run_status,
        execution_backend=run.execution_backend,
        static_analysis_backend=run.static_analysis_backend,
        coverage_rate=run.coverage_rate,
        pack_digest_externally_verified=run.metadata.pack_digest_externally_verified,
        non_exact_output_used=run.metadata.non_exact_output_used,
        reviewer_oracle_reachable=run.metadata.reviewer_oracle_reachable,
        metadata_assisted=run.metadata.metadata_assisted,
        test_assisted=run.metadata.test_assisted,
        pre_review_evidence_revealed=run.metadata.pre_review_evidence_revealed,
        snapshot_integrity_verified=run.metadata.snapshot_integrity_verified,
        snapshot_manifest_digest=run.metadata.snapshot_manifest_digest,
        pack_checksum=run.metadata.pack_checksum,
        pack_release_statement_sha256=run.metadata.pack_release_statement_sha256,
        pack_release_key_id=run.metadata.pack_release_key_id,
        pack_release_proof_required=run.metadata.pack_release_proof_required,
        pack_release_proof_present=bool(
            run.metadata.pack_release_envelope and run.metadata.pack_release_envelope_sha256
        ),
        pack_release_proof_verified=run.metadata.pack_release_proof_verified,
        execution_identity_verified=run.metadata.execution_identity_verified,
        reviewer_config_sha256=run.metadata.reviewer_config_sha256,
        reviewer_containerized=run.metadata.reviewer_containerized,
        reviewer_image_id=run.metadata.reviewer_image_id,
        reviewer_image_digest=run.metadata.reviewer_image_digest,
        evaluation_scope=run.metadata.evaluation_scope,
        include_unverified=include_unverified,
    )
    if not include_unverified:
        if run.metadata.pack_release_envelope and run.metadata.pack_release_envelope_sha256:
            from arena.attestation.pack import pack_release_envelope_sha256

            try:
                if (
                    pack_release_envelope_sha256(run.metadata.pack_release_envelope)
                    != run.metadata.pack_release_envelope_sha256
                ):
                    reasons.append("pack_release_proof_digest_mismatch")
            except (TypeError, ValueError):
                reasons.append("pack_release_proof_invalid")
        if run.metadata.git_dirty is not False:
            reasons.append("dirty_or_unknown_harness")
        if run.metadata.harness_source_sha256 is None:
            reasons.append("harness_source_digest_missing")
        execution_backed = [
            case
            for case in run.case_results
            if case.deterministic_case_score and case.deterministic_case_score.validation_eligible
        ]
        if execution_backed and any(
            case.test_evidence_scope not in {"candidate_influenced", "runner_attested"}
            or case.junit_report_sha256 is None
            or case.junit_node_ids_sha256 is None
            for case in execution_backed
        ):
            reasons.append("machine_test_evidence_missing")
        if execution_backed and any(
            case.test_evidence_scope != "runner_attested" for case in execution_backed
        ):
            reasons.append("candidate_test_evidence_untrusted")
    return sorted(set(reasons))


def trust_decision_from_run(run: RunResult) -> dict[str, object]:
    reasons = eligibility_reasons_from_run(run)
    return {
        "policy_version": 3,
        "assurance": "self_reported",
        "official_verified": False,
        "eligible": not reasons,
        "integrity_admissible": run_integrity_admissible(
            schema_version=run.schema_version, run_status=run.run_status
        ),
        "reasons": reasons,
    }


def leaderboard_eligible(run: RunResult, *, include_unverified: bool = False) -> bool:
    """Whether a RunResult is comparable on the default leaderboard."""
    return not eligibility_reasons_from_run(run, include_unverified=include_unverified)


def leaderboard_rows(
    runs_dir: Path,
    metric: str = "validated_case_rate",
    beta: float = 1.0,
    include_unverified: bool = False,
) -> list[LeaderboardRow]:
    latest: dict[tuple[str, str, str, str | None, str, str, str | None], RunResult] = {}
    for run in load_runs(runs_dir):
        if not leaderboard_eligible(run, include_unverified=include_unverified):
            continue
        # The pack is part of the identity: the same reviewer/model/mode measured
        # on different packs are different results and must not overwrite each
        # other (audit_v1 vs audit_v2 are not comparable).
        pack_identity = (
            run.metadata.snapshot_manifest_digest
            or run.metadata.pack_checksum
            or f"legacy:{run.run_id}"
        )
        reviewer_identity = run.metadata.reviewer_config_sha256 or f"legacy:{run.run_id}"
        key = (
            run.benchmark_set,
            pack_identity,
            run.reviewer,
            run.model,
            run.mode,
            reviewer_identity,
            run.metadata.evaluation_scope,
        )
        previous = latest.get(key)
        if previous is None or completed_timestamp(run.completed_at) > completed_timestamp(
            previous.completed_at
        ):
            latest[key] = run
    rows: list[LeaderboardRow] = [
        {
            "reviewer": run.reviewer,
            "model": run.model or "",
            "score": run.total_score,
            "bugs_found": f"{run.bugs_found}/{run.case_count}",
            "false_positives": run.false_positives,
            "cost": run.total_cost,
            "latency_ms": run.total_latency_ms,
            "run_id": run.run_id,
            "mode": run.mode,
            "completed_at": run.completed_at.isoformat(),
            "metric_value": _metric(run, metric, beta),
            "metric_ci": _metric_ci(run, metric),
            "pack": _pack_label(run),
            "pack_checksum": run.metadata.pack_checksum,
            "pack_snapshot_digest": run.metadata.snapshot_manifest_digest,
            "reviewer_config_sha256": run.metadata.reviewer_config_sha256,
            "evaluation_scope": run.metadata.evaluation_scope,
        }
        for run in latest.values()
    ]
    descending = metric not in {
        "cost_per_validated_fix",
        "false_positives_per_case",
        "latency_per_case_ms",
    }
    return sorted(
        rows,
        key=lambda item: _sort_key(item["metric_value"], descending),
    )


def _metric_ci(run: RunResult, metric: str) -> tuple[float, float] | None:
    """The validated_case_rate confidence interval, for the case-rate metrics only."""
    metrics = run.deterministic_metrics
    if metrics is None or metric not in {"validated_case_rate", "deterministic_pass_rate"}:
        return None
    low, high = metrics.validated_case_rate_ci_low, metrics.validated_case_rate_ci_high
    return (low, high) if low is not None and high is not None else None


def _pack_label(run: RunResult) -> str:
    checksum = run.metadata.pack_checksum
    if not checksum:
        return run.benchmark_set
    suffix = " (tampered!)" if run.metadata.pack_checksum_verified is False else ""
    return f"{run.benchmark_set}@{checksum[:10]}{suffix}"


def _sort_key(value: float | None, descending: bool) -> tuple[bool, float]:
    if value is None:
        return (True, 0.0)
    return (False, -value if descending else value)


def _metric(run: RunResult, metric: str, beta: float) -> float | None:
    if metric in {"score", "review_quality_score"}:
        return run.total_score
    if run.deterministic_metrics is None:
        return None
    metric = "detection_f_beta" if metric == "f_beta" else metric
    metrics = (
        aggregate_deterministic_metrics(
            run.case_results, beta, run.total_cost, run.total_latency_ms
        )
        if metric in {"detection_f_beta", "validated_f_beta"}
        else run.deterministic_metrics
    )
    valid = {
        "detection_f_beta",
        "detection_f1",
        "detection_precision",
        "detection_recall",
        "validated_f_beta",
        "validated_f1",
        "validated_precision",
        "validated_recall",
        "validated_case_rate",
        "complete_repair_rate",
        "bug_completeness_rate",
        "supported_claim_rate",
        "deterministic_pass_rate",
        "patch_apply_rate",
        "test_pass_rate",
        "structural_pass_rate",
        "false_positives_per_case",
        "cost_per_validated_fix",
        "latency_per_case_ms",
    }
    if metric not in valid:
        raise ValueError(f"Unsupported leaderboard metric: {metric}")
    values = {
        "detection_f_beta": metrics.detection_f_beta,
        "detection_f1": metrics.detection_f1,
        "detection_precision": metrics.detection_precision,
        "detection_recall": metrics.detection_recall,
        "validated_f_beta": metrics.validated_f_beta,
        "validated_f1": metrics.validated_f1,
        "validated_precision": metrics.validated_precision,
        "validated_recall": metrics.validated_recall,
        "validated_case_rate": metrics.validated_case_rate,
        "complete_repair_rate": metrics.complete_repair_rate,
        "bug_completeness_rate": metrics.bug_completeness_rate,
        "supported_claim_rate": metrics.supported_claim_rate,
        "deterministic_pass_rate": metrics.deterministic_pass_rate,
        "patch_apply_rate": metrics.patch_apply_rate,
        "test_pass_rate": metrics.test_pass_rate,
        "structural_pass_rate": metrics.structural_pass_rate,
        "false_positives_per_case": metrics.false_positives_per_case,
        "cost_per_validated_fix": metrics.cost_per_validated_fix,
        "latency_per_case_ms": metrics.latency_per_case_ms,
    }
    return values[metric]
