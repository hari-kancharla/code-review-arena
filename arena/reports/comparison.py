from __future__ import annotations

import hashlib
import json
from math import comb
from typing import cast
from urllib.parse import quote

from arena.core.models import BugRepair, CaseResult, RunResult
from arena.reports.leaderboard import trust_decision_from_run


def compare_runs(baseline: RunResult, candidate: RunResult) -> dict[str, object]:
    reasons = _alignment_reasons(baseline, candidate)
    directional = (
        not reasons
        and bool(trust_decision_from_run(baseline)["eligible"])
        and bool(trust_decision_from_run(candidate)["eligible"])
    )
    baseline_cases = {case.case_id: case for case in baseline.case_results}
    candidate_cases = {case.case_id: case for case in candidate.case_results}
    case_ids = sorted(set(baseline_cases) | set(candidate_cases))
    cases = [
        _compare_case(
            case_id,
            baseline_cases.get(case_id),
            candidate_cases.get(case_id),
            baseline_run_id=baseline.run_id,
            candidate_run_id=candidate.run_id,
            aligned=not reasons,
            directional=directional,
        )
        for case_id in case_ids
    ]
    improved = sum(case["transition"] == "improved" for case in cases)
    regressed = sum(case["transition"] == "regressed" for case in cases)
    return {
        "alignment_eligible": not reasons,
        "directional_eligible": directional,
        "reasons": reasons,
        "baseline": _run_summary(baseline),
        "candidate": _run_summary(candidate),
        "summary": {
            "case_count": len(cases),
            "validation_case_count": sum(bool(case.get("validation_eligible")) for case in cases),
            "improved": improved if directional else 0,
            "regressed": regressed if directional else 0,
            "unchanged": (
                sum(case["transition"] == "unchanged" for case in cases) if directional else 0
            ),
            "fail_to_pass": sum(case["transition"] == "fail_to_pass" for case in cases),
            "pass_to_fail": sum(case["transition"] == "pass_to_fail" for case in cases),
            "same_outcome": sum(case["transition"] == "same_outcome" for case in cases),
            "not_validated": sum(case["transition"] == "not_validated" for case in cases),
            "unknown": sum(case["transition"] == "unknown" for case in cases),
            "not_comparable": sum(case["transition"] == "not_comparable" for case in cases),
            "discordant_case_count": improved + regressed if directional else 0,
            "paired_validation_p_value": (
                exact_mcnemar_p_value(improved, regressed) if directional else None
            ),
            "validated_case_rate_delta": (
                _metric_delta(baseline, candidate, "validated_case_rate") if directional else None
            ),
            "detection_f_beta_delta": (
                _metric_delta(baseline, candidate, "detection_f_beta") if directional else None
            ),
            "test_pass_rate_delta": (
                _metric_delta(baseline, candidate, "test_pass_rate") if directional else None
            ),
            "patch_apply_rate_delta": (
                _metric_delta(baseline, candidate, "patch_apply_rate") if directional else None
            ),
            "false_positives_per_case_delta": (
                _metric_delta(baseline, candidate, "false_positives_per_case")
                if directional
                else None
            ),
            "latency_per_case_ms_delta": (
                _metric_delta(baseline, candidate, "latency_per_case_ms") if directional else None
            ),
            "cost_per_validated_fix_delta": (
                _metric_delta(baseline, candidate, "cost_per_validated_fix")
                if directional
                else None
            ),
            "metric_comparison": {
                metric: _metric_comparison(baseline, candidate, metric, eligible=directional)
                for metric in (
                    "validated_case_rate",
                    "detection_f_beta",
                    "test_pass_rate",
                    "patch_apply_rate",
                    "false_positives_per_case",
                    "latency_per_case_ms",
                    "cost_per_validated_fix",
                )
            },
        },
        "cases": cases,
    }


def _alignment_reasons(baseline: RunResult, candidate: RunResult) -> list[str]:
    from arena.experiments.protocol import digest_document, run_protocol

    reasons: list[str] = []
    if baseline.schema_version != 2 or candidate.schema_version != 2:
        reasons.append("unsupported_run_schema")
    if baseline.run_status != "complete" or candidate.run_status != "complete":
        reasons.append("run_not_complete")
    protocol_digests: list[str] = []
    for run in (baseline, candidate):
        if run.measurement_protocol is None or run.measurement_protocol_digest is None:
            reasons.append("measurement_protocol_missing")
            continue
        try:
            stored_digest = digest_document(run.measurement_protocol)
            canonical_digest = digest_document(run_protocol(run))
        except (TypeError, ValueError):
            reasons.append("measurement_protocol_invalid")
            continue
        if stored_digest != run.measurement_protocol_digest:
            reasons.append("measurement_protocol_digest_invalid")
        if canonical_digest != run.measurement_protocol_digest:
            reasons.append("measurement_protocol_not_canonical")
        protocol_digests.append(run.measurement_protocol_digest)
    if len(protocol_digests) == 2 and protocol_digests[0] != protocol_digests[1]:
        reasons.append("measurement_protocol_mismatch")
    if _has_duplicate_case_ids(baseline) or _has_duplicate_case_ids(candidate):
        reasons.append("duplicate_case_ids")
    for run in (baseline, candidate):
        if run.coverage_rate != 1.0:
            reasons.append("incomplete_coverage")
        if run.completed_case_count != len(run.case_results):
            reasons.append("completed_case_count_mismatch")
        if run.eligible_case_count != len(run.case_results):
            reasons.append("eligible_case_count_mismatch")
        if run.deterministic_metrics is None:
            reasons.append("deterministic_metrics_missing")
        else:
            if run.deterministic_metrics.beta != run.beta:
                reasons.append("metric_beta_mismatch")
            expected_validation_count = sum(_validation_eligible(case) for case in run.case_results)
            if run.deterministic_metrics.validated_eligible_case_count != expected_validation_count:
                reasons.append("validation_denominator_mismatch")
    if baseline.benchmark_set != candidate.benchmark_set:
        reasons.append("benchmark_mismatch")
    if baseline.metadata.pack_checksum is None or candidate.metadata.pack_checksum is None:
        reasons.append("pack_digest_missing")
    elif baseline.metadata.pack_checksum != candidate.metadata.pack_checksum:
        reasons.append("pack_revision_mismatch")
    if baseline.mode != candidate.mode:
        reasons.append("mode_mismatch")
    if baseline.beta != candidate.beta:
        reasons.append("beta_mismatch")
    if baseline.coverage_rate == candidate.coverage_rate != 1.0:
        reasons.append("coverage_mismatch")
    if (
        baseline.metadata.snapshot_manifest_digest is None
        or candidate.metadata.snapshot_manifest_digest is None
    ):
        reasons.append("snapshot_manifest_missing")
    elif baseline.metadata.snapshot_manifest_digest != candidate.metadata.snapshot_manifest_digest:
        reasons.append("snapshot_manifest_mismatch")
    if (
        baseline.metadata.snapshot_integrity_verified is not True
        or candidate.metadata.snapshot_integrity_verified is not True
    ):
        reasons.append("snapshot_integrity_unverified")
    if (
        baseline.metadata.prompt_version != candidate.metadata.prompt_version
        or baseline.metadata.benchmark_version != candidate.metadata.benchmark_version
    ):
        reasons.append("scoring_contract_mismatch")
    if baseline.metadata.git_commit is None or candidate.metadata.git_commit is None:
        reasons.append("harness_revision_missing")
    elif baseline.metadata.git_commit != candidate.metadata.git_commit:
        reasons.append("harness_revision_mismatch")
    if baseline.metadata.git_dirty is not False or candidate.metadata.git_dirty is not False:
        reasons.append("dirty_or_unknown_harness")
    if baseline.execution_backend != candidate.execution_backend:
        reasons.append("execution_backend_mismatch")
    if baseline.static_analysis_backend != candidate.static_analysis_backend:
        reasons.append("static_analysis_backend_mismatch")
    if baseline.metadata.docker_runtime != candidate.metadata.docker_runtime:
        reasons.append("docker_runtime_mismatch")
    if (
        baseline.metadata.docker_memory != candidate.metadata.docker_memory
        or baseline.metadata.docker_cpus != candidate.metadata.docker_cpus
        or baseline.metadata.docker_pids != candidate.metadata.docker_pids
        or baseline.metadata.docker_tmpfs_size != candidate.metadata.docker_tmpfs_size
    ):
        reasons.append("docker_resource_policy_mismatch")
    if (
        baseline.metadata.pre_review_execution_backend
        != candidate.metadata.pre_review_execution_backend
        or baseline.metadata.pre_review_static_analysis_backend
        != candidate.metadata.pre_review_static_analysis_backend
        or baseline.metadata.pre_review_evidence_revealed
        != candidate.metadata.pre_review_evidence_revealed
    ):
        reasons.append("pre_review_evidence_mismatch")
    baseline_images = {
        case.case_id: (
            case.execution_image_ref,
            case.execution_image_id,
            case.execution_image_digest,
        )
        for case in baseline.case_results
    }
    candidate_images = {
        case.case_id: (
            case.execution_image_ref,
            case.execution_image_id,
            case.execution_image_digest,
        )
        for case in candidate.case_results
    }
    if baseline.execution_backend == "docker" and (
        any(identity[1] is None for identity in baseline_images.values())
        or any(identity[1] is None for identity in candidate_images.values())
    ):
        reasons.append("case_execution_image_missing")
    if baseline_images != candidate_images:
        reasons.append("case_execution_image_mismatch")
    if (
        baseline.metadata.non_exact_output_used is not False
        or candidate.metadata.non_exact_output_used is not False
    ):
        reasons.append("reviewer_output_not_exact")
    if {case.case_id for case in baseline.case_results} != {
        case.case_id for case in candidate.case_results
    }:
        reasons.append("case_coverage_mismatch")
    baseline_validation = {
        case.case_id: _validation_eligible(case) for case in baseline.case_results
    }
    candidate_validation = {
        case.case_id: _validation_eligible(case) for case in candidate.case_results
    }
    if baseline_validation != candidate_validation:
        reasons.append("validation_eligibility_mismatch")
    return reasons


def _has_duplicate_case_ids(run: RunResult) -> bool:
    return len({case.case_id for case in run.case_results}) != len(run.case_results)


def _validation_eligible(case: CaseResult) -> bool:
    return bool(case.deterministic_case_score and case.deterministic_case_score.validation_eligible)


def _run_summary(run: RunResult) -> dict[str, object]:
    metrics = run.deterministic_metrics
    return {
        "run_id": run.run_id,
        "reviewer": run.reviewer,
        "model": run.model,
        "benchmark_set": run.benchmark_set,
        "mode": run.mode,
        "pack_checksum": run.metadata.pack_checksum,
        "snapshot_manifest_digest": run.metadata.snapshot_manifest_digest,
        "reviewer_config_sha256": run.metadata.reviewer_config_sha256,
        "execution_backend": run.execution_backend,
        "static_analysis_backend": run.static_analysis_backend,
        "pre_review_execution_backend": run.metadata.pre_review_execution_backend,
        "pre_review_static_analysis_backend": run.metadata.pre_review_static_analysis_backend,
        "pre_review_evidence_revealed": run.metadata.pre_review_evidence_revealed,
        "coverage_rate": run.coverage_rate,
        "total_cost": run.total_cost,
        "latency_ms": run.total_latency_ms,
        "metrics": metrics.model_dump(mode="json") if metrics else None,
        "trust": trust_decision_from_run(run),
    }


def _compare_case(
    case_id: str,
    baseline: CaseResult | None,
    candidate: CaseResult | None,
    *,
    baseline_run_id: str,
    candidate_run_id: str,
    aligned: bool,
    directional: bool,
) -> dict[str, object]:
    baseline_failures = set(baseline.failure_reasons if baseline else [])
    candidate_failures = set(candidate.failure_reasons if candidate else [])
    baseline_pass = baseline.deterministic_pass if baseline else None
    candidate_pass = candidate.deterministic_pass if candidate else None
    validation_eligible = bool(
        baseline is not None
        and candidate is not None
        and _validation_eligible(baseline)
        and _validation_eligible(candidate)
    )
    if not aligned:
        transition = "not_comparable"
    elif not validation_eligible:
        transition = "not_validated"
    elif baseline_pass is None or candidate_pass is None:
        transition = "unknown"
    elif not directional:
        transition = (
            "fail_to_pass"
            if candidate_pass and not baseline_pass
            else ("pass_to_fail" if baseline_pass and not candidate_pass else "same_outcome")
        )
    elif candidate_pass and not baseline_pass:
        transition = "improved"
    elif baseline_pass and not candidate_pass:
        transition = "regressed"
    else:
        transition = "unchanged"
    baseline_summary = _case_summary(baseline)
    candidate_summary = _case_summary(candidate)
    evidence_differences = _evidence_differences(baseline, candidate)
    reference_case = candidate or baseline
    assert reference_case is not None
    return {
        "case_id": case_id,
        "title": reference_case.title,
        "category": reference_case.category,
        "severity": reference_case.severity,
        "validation_eligible": validation_eligible,
        "transition": transition,
        "detection_transition": _quality_transition(
            baseline.bug_found if baseline else None,
            candidate.bug_found if candidate else None,
            aligned=aligned,
            directional=directional,
        ),
        "localization_transition": _quality_transition(
            bool(baseline.correct_file and baseline.correct_line) if baseline else None,
            bool(candidate.correct_file and candidate.correct_line) if candidate else None,
            aligned=aligned,
            directional=directional,
        ),
        "false_positive_transition": _false_positive_transition(
            _false_positive_count(baseline) if baseline else None,
            _false_positive_count(candidate) if candidate else None,
            aligned=aligned,
        ),
        "evidence_changed": bool(evidence_differences),
        "evidence_differences": evidence_differences,
        "bugs": _bug_attribution(baseline, candidate, aligned=aligned),
        "baseline": baseline_summary,
        "candidate": candidate_summary,
        "resolved_failure_reasons": sorted(baseline_failures - candidate_failures),
        "new_failure_reasons": sorted(candidate_failures - baseline_failures),
        "baseline_evidence_url": (
            f"/runs/{quote(baseline_run_id, safe='')}/cases/{quote(case_id, safe='')}"
        ),
        "candidate_evidence_url": (
            f"/runs/{quote(candidate_run_id, safe='')}/cases/{quote(case_id, safe='')}"
        ),
    }


def _case_summary(case: CaseResult | None) -> dict[str, object] | None:
    if case is None:
        return None
    return {
        "reviewer_response_sha256": _sha256_text(case.response.raw_response),
        "scored_findings_sha256": _canonical_sha256(
            [item.model_dump(mode="json") for item in case.scored_findings]
        ),
        "suggested_patch_sha256": (
            _sha256_text(case.raw_suggested_patch) if case.raw_suggested_patch is not None else None
        ),
        "applied_patch_sha256": case.patch_sha256,
        "test_stdout_sha256": _sha256_text(case.test_stdout_tail),
        "test_stderr_sha256": _sha256_text(case.test_stderr_tail),
        "validator_results_sha256": _canonical_sha256(case.validator_results),
        "execution_backend": case.execution_backend,
        "static_analysis_backend": case.static_analysis_backend,
        "execution_image_ref": case.execution_image_ref,
        "execution_image_id": case.execution_image_id,
        "execution_image_digest": case.execution_image_digest,
        "findings": _finding_evidence(case),
        "detected": case.bug_found,
        "localized": case.correct_file and case.correct_line,
        "score": case.score,
        "false_positive_count": _false_positive_count(case),
        "patch_provided": case.patch_provided,
        "patch_applied": case.patch_applied,
        "tests_ran": case.tests_ran,
        "tests_passed": case.tests_passed,
        "test_evidence_scope": case.test_evidence_scope,
        "junit_report_sha256": case.junit_report_sha256,
        "junit_node_ids_sha256": case.junit_node_ids_sha256,
        "junit_test_count": case.junit_test_count,
        "validators_run": case.validators_run,
        "validators_passed": case.validators_passed,
        "validation_eligible": _validation_eligible(case),
        "bug_repairs": [repair.model_dump(mode="json") for repair in case.bug_repairs],
        "deterministic_pass": case.deterministic_pass,
        "failure_reasons": case.failure_reasons,
    }


def _evidence_differences(
    baseline: CaseResult | None,
    candidate: CaseResult | None,
) -> list[str]:
    categories = {
        "reviewer_response": lambda case: _sha256_text(case.response.raw_response),
        "findings": lambda case: _canonical_sha256(
            [item.model_dump(mode="json") for item in case.scored_findings]
        ),
        "patch": lambda case: [
            case.patch_sha256,
            _sha256_text(case.raw_suggested_patch or ""),
            case.patch_baseline_tree,
            case.patch_result_tree,
        ],
        "tests": lambda case: [
            case.test_evidence_scope,
            case.junit_report_sha256,
            case.junit_node_ids_sha256,
            case.junit_test_count,
            _sha256_text(case.test_stdout_tail),
            _sha256_text(case.test_stderr_tail),
        ],
        "validators": lambda case: _canonical_sha256(case.validator_results),
        "execution": lambda case: [
            case.execution_backend,
            case.execution_image_ref,
            case.execution_image_id,
            case.execution_image_digest,
        ],
        "bug_attribution": lambda case: _canonical_sha256(
            [repair.model_dump(mode="json") for repair in case.bug_repairs]
        ),
    }
    return [
        category
        for category, evidence in categories.items()
        if (baseline is None) != (candidate is None)
        or (
            baseline is not None
            and candidate is not None
            and evidence(baseline) != evidence(candidate)
        )
    ]


def _finding_evidence(case: CaseResult) -> list[dict[str, object]]:
    findings: list[dict[str, object]] = []
    for index, scored in enumerate(case.scored_findings):
        finding = scored.finding
        identity = _canonical_sha256(
            {
                "case_id": case.case_id,
                "file": finding.file,
                "line_start": finding.line_start,
                "line_end": finding.line_end,
                "matched_bug_index": scored.matched_bug_index,
            }
        )
        findings.append(
            {
                "finding_id": f"finding-{index}-{identity[:16]}",
                "title": finding.title,
                "file": finding.file,
                "line_start": finding.line_start,
                "line_end": finding.line_end,
                "summary": finding.summary,
                "suggested_fix": finding.suggested_fix,
                "severity": finding.severity,
                "category": finding.category,
                "true_positive": scored.is_true_positive,
                "neutral": scored.is_neutral,
                "matched_bug_index": scored.matched_bug_index,
            }
        )
    return findings


def _sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _canonical_sha256(value: object) -> str:
    canonical = json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )
    return _sha256_text(canonical)


def _quality_transition(
    baseline: bool | None,
    candidate: bool | None,
    *,
    aligned: bool,
    directional: bool,
) -> str:
    if not aligned:
        return "not_comparable"
    if baseline is None or candidate is None:
        return "unknown"
    if not directional:
        return "changed" if baseline != candidate else "unchanged"
    if candidate and not baseline:
        return "improved"
    if baseline and not candidate:
        return "regressed"
    return "unchanged"


def _false_positive_count(case: CaseResult) -> int:
    return sum(
        not finding.is_true_positive and not finding.is_neutral for finding in case.scored_findings
    )


def _false_positive_transition(
    baseline: int | None,
    candidate: int | None,
    *,
    aligned: bool,
) -> str:
    if not aligned:
        return "not_comparable"
    if baseline is None or candidate is None:
        return "unknown"
    if candidate > baseline:
        return "increased"
    if candidate < baseline:
        return "decreased"
    return "unchanged"


def _bug_attribution(
    baseline: CaseResult | None,
    candidate: CaseResult | None,
    *,
    aligned: bool,
) -> list[dict[str, object]]:
    baseline_repairs = (
        {repair.bug_id: repair for repair in baseline.bug_repairs} if baseline else {}
    )
    candidate_repairs = (
        {repair.bug_id: repair for repair in candidate.bug_repairs} if candidate else {}
    )
    return [
        {
            "bug_id": bug_id,
            "baseline_detected": baseline_repairs[bug_id].detected
            if bug_id in baseline_repairs
            else None,
            "candidate_detected": candidate_repairs[bug_id].detected
            if bug_id in candidate_repairs
            else None,
            "detection_state": (
                _bug_detection_state(
                    baseline_repairs.get(bug_id),
                    candidate_repairs.get(bug_id),
                )
                if aligned
                else "not_comparable"
            ),
            "evidence_scope": "case_suite_not_per_bug",
            "baseline_in_suite_validation": (
                bool(
                    baseline
                    and _validation_eligible(baseline)
                    and baseline_repairs[bug_id].repaired
                )
                if bug_id in baseline_repairs
                else None
            ),
            "candidate_in_suite_validation": (
                bool(
                    candidate
                    and _validation_eligible(candidate)
                    and candidate_repairs[bug_id].repaired
                )
                if bug_id in candidate_repairs
                else None
            ),
        }
        for bug_id in sorted(set(baseline_repairs) | set(candidate_repairs))
    ]


def _bug_detection_state(baseline: BugRepair | None, candidate: BugRepair | None) -> str:
    if baseline is not None and candidate is not None:
        if baseline.detected and candidate.detected:
            return "detected_by_both"
        if baseline.detected:
            return "detected_by_baseline_only"
        if candidate.detected:
            return "detected_by_candidate_only"
        return "detected_by_neither"
    if baseline is not None:
        return "baseline_attribution_only" if baseline.detected else "baseline_missed"
    if candidate is not None:
        return "candidate_attribution_only" if candidate.detected else "candidate_missed"
    return "not_attributed"


def _metric_comparison(
    baseline: RunResult,
    candidate: RunResult,
    metric: str,
    *,
    eligible: bool,
) -> dict[str, object]:
    baseline_metrics = baseline.deterministic_metrics
    candidate_metrics = candidate.deterministic_metrics
    baseline_value = (
        getattr(baseline_metrics, metric, None) if baseline_metrics is not None else None
    )
    candidate_value = (
        getattr(candidate_metrics, metric, None) if candidate_metrics is not None else None
    )
    baseline_denominator, denominator_label = _metric_denominator(baseline, metric)
    candidate_denominator, candidate_label = _metric_denominator(candidate, metric)
    if denominator_label is None:
        denominator_label = candidate_label
    return {
        "baseline": baseline_value,
        "candidate": candidate_value,
        "delta": (
            round(candidate_value - baseline_value, 6)
            if eligible and baseline_value is not None and candidate_value is not None
            else None
        ),
        "baseline_ci_low": (
            getattr(baseline_metrics, f"{metric}_ci_low", None)
            if baseline_metrics is not None
            else None
        ),
        "baseline_ci_high": (
            getattr(baseline_metrics, f"{metric}_ci_high", None)
            if baseline_metrics is not None
            else None
        ),
        "candidate_ci_low": (
            getattr(candidate_metrics, f"{metric}_ci_low", None)
            if candidate_metrics is not None
            else None
        ),
        "candidate_ci_high": (
            getattr(candidate_metrics, f"{metric}_ci_high", None)
            if candidate_metrics is not None
            else None
        ),
        "baseline_denominator": baseline_denominator,
        "candidate_denominator": candidate_denominator,
        "denominator_label": denominator_label,
        "baseline_support_counts": _metric_support_counts(baseline, metric),
        "candidate_support_counts": _metric_support_counts(candidate, metric),
    }


def _metric_denominator(run: RunResult, metric: str) -> tuple[int | None, str | None]:
    if metric == "validated_case_rate":
        metrics = run.deterministic_metrics
        return (
            metrics.validated_eligible_case_count if metrics is not None else None,
            "validation-eligible cases",
        )
    if metric == "detection_f_beta":
        return (
            sum(case.bugs_total for case in run.case_results),
            "ground-truth bugs (recall support only)",
        )
    if metric == "test_pass_rate":
        return sum(case.tests_ran for case in run.case_results), "tests run"
    if metric == "patch_apply_rate":
        return sum(case.patch_provided for case in run.case_results), "patches provided"
    if metric in {"false_positives_per_case", "latency_per_case_ms"}:
        return (
            sum(case.deterministic_case_score is not None for case in run.case_results),
            "scored cases",
        )
    if metric == "cost_per_validated_fix":
        metrics = run.deterministic_metrics
        if (
            metrics is None
            or metrics.validated_case_rate is None
            or metrics.validated_eligible_case_count is None
        ):
            return None, None
        return (
            round(metrics.validated_case_rate * metrics.validated_eligible_case_count),
            "validated fixes",
        )
    return None, None


def _metric_support_counts(
    run: RunResult,
    metric: str,
) -> dict[str, int] | None:
    if metric != "detection_f_beta":
        return None
    scores = [
        case.deterministic_case_score
        for case in run.case_results
        if case.deterministic_case_score is not None
    ]
    return {
        "true_positive": sum(score.true_positive_count for score in scores),
        "false_positive": sum(score.false_positive_count for score in scores),
        "false_negative": sum(score.false_negative_count for score in scores),
    }


def exact_mcnemar_p_value(improved: int, regressed: int) -> float:
    discordant = improved + regressed
    if discordant == 0:
        return 1.0
    smaller = min(improved, regressed)
    tail = float(sum(comb(discordant, index) for index in range(smaller + 1))) / float(
        2**discordant
    )
    return round(float(min(1.0, tail * 2)), 6)


def _metric_delta(baseline: RunResult, candidate: RunResult, metric: str) -> float | None:
    if baseline.deterministic_metrics is None or candidate.deterministic_metrics is None:
        return None
    baseline_value = getattr(baseline.deterministic_metrics, metric, None)
    candidate_value = getattr(candidate.deterministic_metrics, metric, None)
    if baseline_value is None or candidate_value is None:
        return None
    return round(
        cast(float, candidate_value) - cast(float, baseline_value),
        6,
    )
