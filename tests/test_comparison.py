from datetime import UTC, datetime

import pytest

from arena.core.models import (
    BugRepair,
    CaseResult,
    DeterministicCaseScore,
    DeterministicMetrics,
    ReviewerResponse,
    ReviewResult,
    RunMetadata,
    RunResult,
    ScoreBreakdown,
)
from arena.experiments.protocol import digest_document, run_protocol
from arena.reports.comparison import compare_runs


def _case(case_id: str, passed: bool) -> CaseResult:
    deterministic = DeterministicCaseScore(
        case_id=case_id,
        detected_bug=True,
        localized_correctly=True,
        patch_provided=True,
        patch_applied=True,
        tests_ran=True,
        tests_passed=passed,
        structural_validation_ran=False,
        structural_validation_passed=None,
        true_positive_count=1,
        false_positive_count=0,
        false_negative_count=0,
        precision=1.0,
        recall=1.0,
        f1=1.0,
        f_beta=1.0,
        patch_apply_score=1.0,
        execution_score=1.0 if passed else 0.0,
        structural_score=1.0,
        deterministic_pass=passed,
        validation_eligible=True,
        failure_reasons=[] if passed else ["tests_failed"],
    )
    return CaseResult(
        case_id=case_id,
        title=f"Case {case_id}",
        category="correctness",
        severity="high",
        ground_truth_summary="A seeded defect.",
        response=ReviewerResponse(
            raw_response="{}",
            parsed_response=ReviewResult(
                findings=[], overall_risk="none", review_summary="No finding."
            ),
        ),
        scored_findings=[],
        breakdown=ScoreBreakdown(),
        score=50.0 if passed else 0.0,
        bug_found=True,
        correct_file=True,
        correct_line=True,
        line_match="exact",
        false_positive_count=0,
        deterministic_case_score=deterministic,
        patch_provided=True,
        patch_applied=True,
        deterministic_pass=passed,
        execution_backend="docker",
        execution_image_ref="arena-bench:1",
        execution_image_id="sha256:image",
        execution_image_digest="sha256:manifest",
        tests_ran=True,
        tests_passed=passed,
        test_evidence_scope="runner_attested",
        junit_report_sha256="d" * 64,
        junit_node_ids_sha256="e" * 64,
        junit_test_count=1,
        failure_reasons=[] if passed else ["tests_failed"],
    )


def _run(
    run_id: str,
    cases: list[CaseResult],
    *,
    validated_rate: float,
    pack_checksum: str = "a" * 64,
) -> RunResult:
    now = datetime.now(UTC)
    result = RunResult(
        run_id=run_id,
        benchmark_set="audit_v1",
        reviewer="docker-command",
        model="model-v1",
        started_at=now,
        completed_at=now,
        metadata=RunMetadata(
            prompt_version="v2",
            benchmark_version="audit_v1",
            evaluation_scope="full-pack",
            git_commit="f" * 40,
            git_dirty=False,
            harness_source_sha256="1" * 64,
            reviewer_oracle_reachable=False,
            metadata_assisted=False,
            test_assisted=False,
            pack_checksum=pack_checksum,
            pack_digest_externally_verified=True,
            pack_release_statement_sha256="d" * 64,
            pack_release_key_id="publisher/test-1",
            snapshot_manifest_digest="b" * 64,
            snapshot_integrity_verified=True,
            execution_identity_verified=True,
            reviewer_config_sha256="c" * 64,
            non_exact_output_used=False,
            reviewer_parse_status_counts={"exact": len(cases)},
        ),
        case_results=cases,
        total_score=sum(case.score for case in cases),
        schema_version=2,
        run_status="complete",
        execution_backend="docker",
        eligible_case_count=len(cases),
        completed_case_count=len(cases),
        coverage_rate=1.0,
        mode="full",
        deterministic_metrics=DeterministicMetrics(
            beta=1.0,
            false_positives_per_case=0.0,
            latency_per_case_ms=100.0,
            validated_case_rate=validated_rate,
            validated_eligible_case_count=len(cases),
            detection_f_beta=1.0,
            test_pass_rate=validated_rate,
            patch_apply_rate=1.0,
        ),
        bugs_found=len(cases),
        correct_files=len(cases),
        correct_lines=len(cases),
        false_positives=0,
        total_cost=0.1,
        total_latency_ms=100 * len(cases),
    )
    protocol = run_protocol(result)
    return result.model_copy(
        update={
            "measurement_protocol": protocol,
            "measurement_protocol_digest": digest_document(protocol),
        }
    )


def test_compare_runs_reports_case_deltas_and_metric_changes():
    baseline = _run(
        "baseline",
        [_case("case-a", False), _case("case-b", True)],
        validated_rate=0.5,
    )
    candidate = _run(
        "candidate",
        [_case("case-a", True), _case("case-b", False)],
        validated_rate=0.5,
    )

    result = compare_runs(baseline, candidate)

    assert result["alignment_eligible"] is True
    assert result["summary"]["improved"] == 1
    assert result["summary"]["regressed"] == 1
    assert result["summary"]["paired_validation_p_value"] == 1.0
    assert result["summary"]["metric_comparison"]["validated_case_rate"] == {
        "baseline": 0.5,
        "candidate": 0.5,
        "delta": 0.0,
        "baseline_ci_low": None,
        "baseline_ci_high": None,
        "candidate_ci_low": None,
        "candidate_ci_high": None,
        "baseline_denominator": 2,
        "candidate_denominator": 2,
        "denominator_label": "validation-eligible cases",
        "baseline_support_counts": None,
        "candidate_support_counts": None,
    }
    assert [case["transition"] for case in result["cases"]] == ["improved", "regressed"]
    assert result["cases"][0]["resolved_failure_reasons"] == ["tests_failed"]
    assert result["cases"][1]["new_failure_reasons"] == ["tests_failed"]


def test_compare_runs_refuses_cross_pack_revisions():
    baseline = _run("baseline", [_case("case-a", False)], validated_rate=0.0)
    candidate = _run(
        "candidate", [_case("case-a", True)], validated_rate=1.0, pack_checksum="d" * 64
    )

    result = compare_runs(baseline, candidate)

    assert result["alignment_eligible"] is False
    assert result["summary"]["validated_case_rate_delta"] is None
    assert result["summary"]["improved"] == 0
    assert result["summary"]["not_comparable"] == 1
    assert result["cases"][0]["transition"] == "not_comparable"
    assert "pack_revision_mismatch" in result["reasons"]


@pytest.mark.parametrize(
    ("field", "value", "reason"),
    [
        ("beta", 2.0, "beta_mismatch"),
        ("coverage_rate", 0.5, "incomplete_coverage"),
    ],
)
def test_compare_runs_rejects_different_scoring_coverage(field, value, reason):
    baseline = _run("baseline", [_case("case-a", False)], validated_rate=0.0)
    candidate = baseline.model_copy(deep=True, update={"run_id": "candidate", field: value})

    result = compare_runs(baseline, candidate)

    assert result["alignment_eligible"] is False
    assert reason in result["reasons"]


def test_compare_runs_rejects_different_snapshot_and_case_images():
    baseline = _run("baseline", [_case("case-a", False)], validated_rate=0.0)
    candidate = baseline.model_copy(deep=True, update={"run_id": "candidate"})
    candidate.metadata = candidate.metadata.model_copy(
        update={"snapshot_manifest_digest": "e" * 64}
    )
    candidate.case_results = [
        candidate.case_results[0].model_copy(update={"execution_image_id": "sha256:candidate"})
    ]

    result = compare_runs(baseline, candidate)

    assert "snapshot_manifest_mismatch" in result["reasons"]
    assert "case_execution_image_mismatch" in result["reasons"]


def test_compare_runs_rejects_execution_environment_drift():
    baseline = _run("baseline", [_case("case-a", True)], validated_rate=1.0)
    candidate = baseline.model_copy(deep=True, update={"run_id": "candidate"})
    candidate.metadata = candidate.metadata.model_copy(
        update={"docker_memory": "4g", "docker_runtime": "runsc"}
    )

    result = compare_runs(baseline, candidate)

    assert "docker_resource_policy_mismatch" in result["reasons"]
    assert "docker_runtime_mismatch" in result["reasons"]


def test_compare_runs_rejects_missing_docker_case_image_identity():
    baseline = _run("baseline", [_case("case-a", False)], validated_rate=0.0)
    candidate = _run("candidate", [_case("case-a", True)], validated_rate=1.0)
    candidate.case_results = [
        candidate.case_results[0].model_copy(
            update={"execution_image_id": None, "execution_image_digest": None}
        )
    ]

    result = compare_runs(baseline, candidate)

    assert "case_execution_image_missing" in result["reasons"]


def test_compare_runs_reports_exact_paired_test_and_bug_attribution():
    baseline_case = _case("case-a", False).model_copy(
        update={
            "bug_repairs": [
                BugRepair(bug_id="bug-1", detected=True, repaired=True),
            ]
        }
    )
    candidate_case = _case("case-a", True).model_copy(
        update={
            "bug_repairs": [
                BugRepair(bug_id="bug-1", detected=False, repaired=False),
            ]
        }
    )
    baseline = _run("baseline", [baseline_case], validated_rate=0.0)
    candidate = _run("candidate", [candidate_case], validated_rate=1.0)

    result = compare_runs(baseline, candidate)

    assert result["summary"]["discordant_case_count"] == 1
    assert result["summary"]["paired_validation_p_value"] == 1.0
    assert result["cases"][0]["bugs"] == [
        {
            "bug_id": "bug-1",
            "baseline_detected": True,
            "candidate_detected": False,
            "detection_state": "detected_by_baseline_only",
            "evidence_scope": "case_suite_not_per_bug",
            "baseline_in_suite_validation": True,
            "candidate_in_suite_validation": False,
        }
    ]


def test_compare_runs_returns_metric_specific_denominators():
    baseline_cases = [_case("case-a", True), _case("case-b", True)]
    candidate_cases = [_case("case-a", True), _case("case-b", True)]
    baseline_cases[1] = baseline_cases[1].model_copy(
        update={
            "tests_ran": False,
            "deterministic_case_score": baseline_cases[1].deterministic_case_score.model_copy(
                update={"validation_eligible": False, "tests_ran": False}
            ),
        }
    )
    candidate_cases[1] = candidate_cases[1].model_copy(
        update={
            "tests_ran": False,
            "deterministic_case_score": candidate_cases[1].deterministic_case_score.model_copy(
                update={"validation_eligible": False, "tests_ran": False}
            ),
        }
    )
    baseline = _run("baseline", baseline_cases, validated_rate=1.0)
    candidate = _run("candidate", candidate_cases, validated_rate=1.0)
    baseline.deterministic_metrics = baseline.deterministic_metrics.model_copy(
        update={"validated_eligible_case_count": 1}
    )
    candidate.deterministic_metrics = candidate.deterministic_metrics.model_copy(
        update={"validated_eligible_case_count": 1}
    )

    result = compare_runs(baseline, candidate)
    metrics = result["summary"]["metric_comparison"]

    assert metrics["validated_case_rate"]["baseline_denominator"] == 1
    assert metrics["validated_case_rate"]["denominator_label"] == "validation-eligible cases"
    assert metrics["test_pass_rate"]["baseline_denominator"] == 1
    assert metrics["test_pass_rate"]["denominator_label"] == "tests run"
    assert metrics["detection_f_beta"]["baseline_denominator"] == 2
    assert metrics["detection_f_beta"]["denominator_label"] == (
        "ground-truth bugs (recall support only)"
    )
    assert metrics["detection_f_beta"]["baseline_support_counts"] == {
        "true_positive": 2,
        "false_positive": 0,
        "false_negative": 0,
    }


def test_compare_runs_uses_exact_paired_validation_test():
    baseline = _run(
        "baseline",
        [
            _case("case-a", False),
            _case("case-b", False),
            _case("case-c", False),
            _case("case-d", True),
        ],
        validated_rate=0.5,
    )
    candidate = _run(
        "candidate",
        [
            _case("case-a", True),
            _case("case-b", True),
            _case("case-c", True),
            _case("case-d", False),
        ],
        validated_rate=0.5,
    )

    result = compare_runs(baseline, candidate)

    assert result["summary"]["discordant_case_count"] == 4
    assert result["summary"]["paired_validation_p_value"] == 0.625


def test_compare_runs_excludes_ineligible_cases_from_paired_validation():
    baseline_case = _case("case-a", True)
    candidate_case = _case("case-a", True)
    baseline_case = baseline_case.model_copy(
        update={
            "deterministic_case_score": baseline_case.deterministic_case_score.model_copy(
                update={"validation_eligible": False}
            ),
        }
    )
    candidate_case = candidate_case.model_copy(
        update={
            "deterministic_case_score": candidate_case.deterministic_case_score.model_copy(
                update={"validation_eligible": False}
            ),
        }
    )
    baseline = _run("baseline", [baseline_case], validated_rate=0.0)
    candidate = _run("candidate", [candidate_case], validated_rate=0.0)
    baseline.deterministic_metrics = baseline.deterministic_metrics.model_copy(
        update={"validated_eligible_case_count": 0}
    )
    candidate.deterministic_metrics = candidate.deterministic_metrics.model_copy(
        update={"validated_eligible_case_count": 0}
    )

    result = compare_runs(baseline, candidate)

    assert result["summary"]["validation_case_count"] == 0
    assert result["summary"]["improved"] == 0
    assert result["summary"]["not_validated"] == 1
    assert result["cases"][0]["transition"] == "not_validated"


def test_compare_runs_suppresses_directional_claims_for_policy_ineligible_runs():
    baseline = _run("baseline", [_case("case-a", False)], validated_rate=0.0)
    candidate = _run("candidate", [_case("case-a", True)], validated_rate=1.0)
    candidate.metadata = candidate.metadata.model_copy(
        update={"pack_digest_externally_verified": False}
    )

    result = compare_runs(baseline, candidate)

    assert result["alignment_eligible"] is True
    assert result["directional_eligible"] is False
    assert result["summary"]["improved"] == 0
    assert result["summary"]["fail_to_pass"] == 1
    assert result["summary"]["paired_validation_p_value"] is None
    assert result["cases"][0]["transition"] == "fail_to_pass"


def test_compare_runs_uses_authoritative_legacy_nested_validation_score():
    payload = _case("case-a", True).model_dump(mode="json")
    assert "validation_eligible" not in payload
    restored = CaseResult.model_validate(payload)
    baseline = _run("baseline", [restored], validated_rate=1.0)
    candidate = _run("candidate", [restored], validated_rate=1.0)

    result = compare_runs(baseline, candidate)

    assert result["directional_eligible"] is True
    assert result["summary"]["validation_case_count"] == 1
    assert result["cases"][0]["transition"] == "unchanged"


def test_compare_runs_rejects_validation_denominator_mismatch():
    baseline = _run("baseline", [_case("case-a", True)], validated_rate=1.0)
    candidate = _run("candidate", [_case("case-a", True)], validated_rate=1.0)
    candidate.deterministic_metrics = candidate.deterministic_metrics.model_copy(
        update={"validated_eligible_case_count": 0}
    )

    result = compare_runs(baseline, candidate)

    assert "validation_denominator_mismatch" in result["reasons"]


def test_compare_runs_rejects_duplicate_case_ids_and_metric_beta_mismatch():
    baseline = _run("baseline", [_case("case-a", False)], validated_rate=0.0)
    candidate = _run("candidate", [_case("case-a", True)], validated_rate=1.0)
    candidate.case_results = [candidate.case_results[0], candidate.case_results[0]]
    candidate.completed_case_count = 2
    candidate.eligible_case_count = 2
    candidate.deterministic_metrics = candidate.deterministic_metrics.model_copy(
        update={"beta": 2.0}
    )

    result = compare_runs(baseline, candidate)

    assert "duplicate_case_ids" in result["reasons"]
    assert "metric_beta_mismatch" in result["reasons"]


def test_compare_runs_preserves_explicit_self_reported_assurance():
    baseline = _run("baseline", [_case("case-a", False)], validated_rate=0.0)
    candidate = _run("candidate", [_case("case-a", True)], validated_rate=1.0)

    result = compare_runs(baseline, candidate)

    assert result["alignment_eligible"] is True
    assert result["baseline"]["trust"]["assurance"] == "self_reported"
    assert result["baseline"]["trust"]["official_verified"] is False
