"""The run leads with a repair verdict that never over-claims."""

from __future__ import annotations

from arena.cli.verdict import repair_verdict
from arena.core.models import CaseResult, DeterministicCaseScore, RunResult


def _item(
    passed: bool | None,
    scope: str | None = "candidate_influenced",
    *,
    eligible: bool = True,
    ran: bool = True,
    reasons: list[str] | None = None,
) -> CaseResult:
    score = DeterministicCaseScore.model_construct(
        validation_eligible=eligible, failure_reasons=reasons or []
    )
    return CaseResult.model_construct(
        case_id="c",
        deterministic_pass=passed,
        test_evidence_scope=scope,
        tests_ran=ran,
        deterministic_case_score=score,
    )


def _run(
    items: list[CaseResult],
    *,
    mode: str = "full",
    found: int = 0,
    skipped: list[str] | None = None,
    stopped: str | None = None,
    backend: str = "trusted-local",
) -> RunResult:
    return RunResult.model_construct(
        mode=mode,
        case_results=items,
        case_count=len(items),
        bugs_found=found,
        skipped_case_ids=skipped or [],
        budget_stopped_reason=stopped,
        execution_backend=backend,
    )


def test_review_only_mode_is_not_measured_and_says_how_to_measure() -> None:
    verdict = repair_verdict(_run([_item(True)], mode="review"))
    assert verdict.label == "NOT MEASURED"
    assert "--mode full" in verdict.detail


def test_detection_without_repair_fails_even_when_every_bug_was_found() -> None:
    verdict = repair_verdict(_run([_item(False) for _ in range(10)], found=10))
    assert verdict.label == "REPAIR FAILED"
    assert "0/10" in verdict.detail and "10 of 10" in verdict.detail


def test_nothing_executed_is_not_a_failed_repair() -> None:
    items = [_item(False, None, ran=False, reasons=["execution_inconclusive"]) for _ in range(3)]
    verdict = repair_verdict(_run(items, backend="none"))
    assert verdict.label == "NOT MEASURED"
    assert "did not execute" in verdict.detail


def test_candidate_influenced_pass_is_not_called_verified() -> None:
    verdict = repair_verdict(_run([_item(True)]))
    assert verdict.label == "REPAIR PASSED"
    assert "unverified" in verdict.detail


def test_only_runner_attested_passes_are_verified() -> None:
    assert repair_verdict(_run([_item(True, "runner_attested")])).label == "REPAIR VERIFIED"


def test_budget_stopped_pass_is_not_measured_not_passed() -> None:
    verdict = repair_verdict(_run([_item(True)], skipped=["a", "b"], stopped="max_wall_seconds"))
    assert verdict.label == "NOT MEASURED"
    assert "2 case(s) skipped" in verdict.detail


def test_budget_stopped_failure_is_still_a_failure_with_coverage_note() -> None:
    verdict = repair_verdict(_run([_item(False)], skipped=["a"], stopped="max_wall_seconds"))
    assert verdict.label == "REPAIR FAILED"
    assert "incomplete" in verdict.detail


def test_no_execution_backed_case_is_not_measured() -> None:
    assert repair_verdict(_run([_item(None, None, eligible=False)])).label == "NOT MEASURED"
