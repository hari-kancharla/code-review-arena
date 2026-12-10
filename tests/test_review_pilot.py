import json
import re
from pathlib import Path

import pytest

from arena.core.models import Finding, ReviewerResponse, ReviewResult
from arena.review_eval import run_review_evaluation
from arena.reviewers.base import BaseReviewer


def dataset_file(tmp_path: Path) -> Path:
    provenance = {
        "adjudicator": "dataset-maintainer",
        "adjudicated_at": "2026-10-18",
        "method": "human_adjudicated",
        "source_ref": "fixture-rubric-1",
    }
    examples = []
    for index in range(3):
        examples.append(
            {
                "id": f"pr-{index}",
                "repository": "example/billing",
                "pull_request": index + 1,
                "base_revision": "a" * 40,
                "head_revision": str(index + 1) * 40,
                "title": "Update billing",
                "stack": ["python"],
                "diff": f"--- a/billing.py\n+++ b/billing.py\n@@ -1 +1 @@\n-old\n+amount{index}\n",
                "relevant_files": {"billing.py": f"amount{index} = 100\n"},
                "issues": (
                    [
                        {
                            "id": "missing-tax",
                            "file": "billing.py",
                            "line_start": 1,
                            "line_end": 1,
                            "summary": "Invoice total omits tax.",
                            "severity": "high",
                        }
                    ]
                    if index == 0
                    else []
                ),
                "clean_negative": index != 0,
                "label_provenance": provenance,
            }
        )
    path = tmp_path / "dataset.json"
    path.write_text(json.dumps({"schema_version": "1", "examples": examples}))
    return path


def finding(summary="Invoice total omits tax."):
    return Finding(
        title="Billing issue",
        summary=summary,
        file="billing.py",
        line_start=1,
        line_end=1,
        category="correctness",
        severity="high",
        evidence=summary,
        confidence=0.9,
    )


class Reviewer(BaseReviewer):
    name = "fixture"
    model = "fixture"
    oracle_reachable = False

    def __init__(self, callback=None):
        self.callback = callback or (lambda context: [])
        self.contexts = []

    def review(self, context):
        self.contexts.append(context)
        result = ReviewResult(
            findings=self.callback(context),
            overall_risk="medium",
            review_summary="Fixture response",
        )
        return ReviewerResponse(raw_response=result.model_dump_json(), parsed_response=result)


def test_same_line_unrelated_complaint_never_receives_issue_credit(tmp_path):
    report = run_review_evaluation(
        dataset_file(tmp_path),
        Reviewer(
            lambda context: (
                [finding("Network timeout should be longer.")] if "amount0" in context.diff else []
            )
        ),
    )
    assert report["aggregate"]["issue_precision"] is None
    assert report["aggregate"]["issue_recall"] is None
    assert report["results"][0]["matched_count"] == 0


def test_full_findings_and_raw_response_survive_collection(tmp_path):
    report = run_review_evaluation(dataset_file(tmp_path), Reviewer(lambda context: [finding()]))
    result = report["results"][0]
    assert result["findings"][0]["summary"] == "Invoice total omits tax."
    assert json.loads(result["raw_response"])["findings"] == result["findings"]


def test_unavailable_clean_reviews_cannot_improve_false_alarm_rate(tmp_path):
    def callback(context):
        if "amount2" in context.diff:
            raise RuntimeError("review service unavailable")
        return []

    report = run_review_evaluation(dataset_file(tmp_path), Reviewer(callback))
    assert report["aggregate"]["clean_negative_count"] == 2
    assert report["aggregate"]["clean_negative_false_alarm_rate"] is None
    assert report["aggregate"]["invalid_reviewer_outputs"] == 1


def judge(report, verdict="known_issue", *, method="human_review"):
    from arena.review_eval.adjudication import adjudication_template

    document = adjudication_template(report)
    document.update(assessor="test-assessor", method=method)
    for decision in document["decisions"]:
        decision.update(
            verdict=verdict,
            issue_id="missing-tax" if verdict == "known_issue" else None,
            rationale="Checked the precise cause and consequence.",
            evidence="Fixture source and reproducer support this decision.",
        )
    return document


def only_bug(context):
    return [finding()] if "amount0" in context.diff else []


def test_verified_findings_score_correctly_without_rerunning_reviewer(tmp_path):
    from arena.review_eval.adjudication import score_review_evaluation

    reviewer = Reviewer(only_bug)
    original = run_review_evaluation(dataset_file(tmp_path), reviewer)
    report = score_review_evaluation(original, judge(original))
    assert len(reviewer.contexts) == 3
    assert report["quality_status"] == "complete"
    assert report["aggregate"]["issue_precision"] == 1.0
    assert report["aggregate"]["issue_recall"] == 1.0
    assert report["aggregate"]["clean_negative_false_alarm_rate"] == 0.0
    assert report["evidence_sha256"] == original["evidence_sha256"]
    assert original["quality_status"] == "incomplete"


def test_false_complaint_on_expected_line_scores_zero_after_adjudication(tmp_path):
    from arena.review_eval.adjudication import score_review_evaluation

    report = run_review_evaluation(dataset_file(tmp_path), Reviewer(only_bug))
    scored = score_review_evaluation(report, judge(report, "false_positive"))
    assert scored["aggregate"]["issue_precision"] == 0.0
    assert scored["aggregate"]["issue_recall"] == 0.0
    assert scored["aggregate"]["issue_f1"] == 0.0
    assert scored["results"][0]["false_negative_ids"] == ["missing-tax"]


def test_duplicate_findings_never_multiply_issue_credit(tmp_path):
    from arena.review_eval.adjudication import score_review_evaluation

    report = run_review_evaluation(
        dataset_file(tmp_path),
        Reviewer(lambda c: [finding(), finding()] if "amount0" in c.diff else []),
    )
    scored = score_review_evaluation(report, judge(report))
    assert scored["aggregate"]["matched_issue_total"] == 1
    assert scored["aggregate"]["duplicate_total"] == 1
    assert scored["aggregate"]["issue_precision"] == 0.5
    assert scored["aggregate"]["issue_recall"] == 1.0


def test_valid_novel_finding_is_not_automatically_a_false_positive(tmp_path):
    from arena.review_eval.adjudication import score_review_evaluation

    report = run_review_evaluation(dataset_file(tmp_path), Reviewer(only_bug))
    scored = score_review_evaluation(report, judge(report, "novel_issue"))
    assert scored["aggregate"]["true_positive_total"] == 1
    assert scored["aggregate"]["false_positive_total"] == 0
    assert scored["aggregate"]["issue_precision"] == 1.0
    assert scored["aggregate"]["issue_recall"] == 0.0


def test_accepted_finding_on_clean_pr_requires_reconsidering_the_clean_label(tmp_path):
    from arena.review_eval.adjudication import score_review_evaluation

    report = run_review_evaluation(
        dataset_file(tmp_path), Reviewer(lambda c: [finding()] if "amount1" in c.diff else [])
    )
    scored = score_review_evaluation(report, judge(report, "novel_issue"))
    assert scored["aggregate"]["issue_precision"] is None
    assert scored["aggregate"]["clean_negative_false_alarm_rate"] is None
    assert (
        "clean_label_conflicts_with_accepted_finding" in scored["results"][1]["eligibility_reasons"]
    )


@pytest.mark.parametrize("change", ["response", "dataset", "row_removed", "row_duplicated"])
def test_capture_tampering_is_rejected(tmp_path, change):
    from arena.review_eval.adjudication import score_review_evaluation

    report = run_review_evaluation(dataset_file(tmp_path), Reviewer(only_bug))
    if change == "response":
        report["capture"]["results"][0]["raw_response"] = "changed"
    elif change == "dataset":
        report["capture"]["dataset_snapshot"]["examples"][0]["issues"] = []
    elif change == "row_removed":
        report["capture"]["results"].pop()
    else:
        report["capture"]["results"].append(report["capture"]["results"][0])
    with pytest.raises(ValueError, match="digest mismatch"):
        score_review_evaluation(report)


@pytest.mark.parametrize(
    "change", ["evaluation_sha256", "dataset_sha256", "finding_sha256", "issue_id", "index"]
)
def test_stale_or_foreign_adjudication_is_rejected(tmp_path, change):
    from arena.review_eval.adjudication import score_review_evaluation

    report = run_review_evaluation(dataset_file(tmp_path), Reviewer(only_bug))
    document = judge(report)
    if change in {"evaluation_sha256", "dataset_sha256"}:
        document[change] = "0" * 64
    elif change == "index":
        document["decisions"][0]["finding_index"] = 15
    else:
        document["decisions"][0][change] = "0" * 64 if "sha" in change else "foreign-issue"
    with pytest.raises(ValueError):
        score_review_evaluation(report, document)


def test_partial_or_uncertain_adjudication_withholds_headlines(tmp_path):
    from arena.review_eval.adjudication import adjudication_template, score_review_evaluation

    report = run_review_evaluation(dataset_file(tmp_path), Reviewer(only_bug))
    scored = score_review_evaluation(report, adjudication_template(report))
    assert scored["aggregate"]["issue_recall"] is None
    assert scored["aggregate"]["unadjudicated_finding_total"] == 1
    assert len(scored["results"]) == 3


@pytest.mark.parametrize("method", ["calibration", "model_assisted"])
def test_nonindependent_judgments_remain_visible_without_headline_credit(tmp_path, method):
    from arena.review_eval.adjudication import score_review_evaluation

    report = run_review_evaluation(dataset_file(tmp_path), Reviewer(only_bug))
    scored = score_review_evaluation(report, judge(report, method=method))
    assert scored["aggregate"]["true_positive_total"] == 1
    assert scored["aggregate"]["issue_recall"] is None


def test_model_receives_only_blind_context_and_cannot_mutate_dataset_snapshot(tmp_path):
    reviewer = Reviewer()
    report = run_review_evaluation(dataset_file(tmp_path), reviewer)
    assert reviewer.contexts[0].case.id.startswith("opaque-")
    assert reviewer.contexts[0].case.description == ""
    assert reviewer.contexts[0].test_output == ""
    assert reviewer.contexts[0].case_dir is None
    reviewer.contexts[0].relevant_files["billing.py"] = "changed"
    assert (
        report["capture"]["dataset_snapshot"]["examples"][0]["relevant_files"]["billing.py"]
        != "changed"
    )


def test_uncertain_labels_are_collected_but_not_silently_excluded(tmp_path):
    path = dataset_file(tmp_path)
    doc = json.loads(path.read_text())
    doc["examples"][1]["label_status"] = "uncertain"
    path.write_text(json.dumps(doc))
    reviewer = Reviewer()
    report = run_review_evaluation(path, reviewer)
    assert len(reviewer.contexts) == 3
    assert report["aggregate"]["attempted_examples"] == 3
    assert report["aggregate"]["uncertain_examples"] == 1
    assert report["aggregate"]["issue_recall"] is None


def test_duplicate_pr_with_different_id_is_rejected(tmp_path):
    from arena.review_eval import load_review_dataset

    path = dataset_file(tmp_path)
    doc = json.loads(path.read_text())
    copied = {**doc["examples"][0], "id": "different-id"}
    doc["examples"].append(copied)
    path.write_text(json.dumps(doc))
    with pytest.raises(ValueError, match="multiple ids"):
        load_review_dataset(path)


def test_stored_headline_numbers_are_recomputed_from_evidence(tmp_path):
    from arena.review_eval.adjudication import load_scored_evaluation

    report = run_review_evaluation(dataset_file(tmp_path), Reviewer(only_bug))
    report["aggregate"]["issue_precision"] = 1.0
    path = tmp_path / "forged-scores.json"
    path.write_text(json.dumps(report))
    assert load_scored_evaluation(path)["aggregate"]["issue_precision"] is None


def test_pilot_freezes_plan_before_calls_counterbalances_and_keeps_trials(tmp_path):
    from arena.review_eval.pilot import run_review_pilot

    output = tmp_path / "pilot"
    calls = []

    def factory(arm):
        def callback(context):
            assert (output / "plan.json").is_file()
            calls.append(arm)
            return []

        return Reviewer(callback)

    report = run_review_pilot(
        dataset_file(tmp_path),
        lambda: factory("baseline"),
        lambda: factory("candidate"),
        output,
        trials=2,
        seed=17,
    )
    plan = json.loads((output / "plan.json").read_text())["plan"]
    assert report["unique_pr_count"] == 3
    assert report["trial_count"] == 2
    assert report["planned_calls"] == 12
    assert len(calls) == 12
    assert {tuple(s["order"]) for s in plan["schedule"]} == {
        ("baseline", "candidate"),
        ("candidate", "baseline"),
    }
    assert calls == [arm for step in plan["schedule"] for arm in step["order"]]
    assert (output / "baseline-02.adjudication.json").is_file()
    assert (output / "comparison-02.html").is_file()


def test_missing_planned_trial_is_rejected_instead_of_improving_report(tmp_path):
    from arena.review_eval.pilot import refresh_review_pilot, run_review_pilot

    output = tmp_path / "pilot"
    run_review_pilot(dataset_file(tmp_path), Reviewer, Reviewer, output, trials=2)
    (output / "candidate-02.json").unlink()
    with pytest.raises(ValueError, match="missing planned evaluation"):
        refresh_review_pilot(output)


def test_pilot_cannot_overwrite_existing_work_or_evidence(tmp_path):
    from arena.review_eval.pilot import run_review_pilot

    output = tmp_path / "pilot"
    output.mkdir()
    (output / "precious.txt").write_text("keep")
    with pytest.raises(ValueError, match="never overwritten"):
        run_review_pilot(dataset_file(tmp_path), Reviewer, Reviewer, output)
    assert (output / "precious.txt").read_text() == "keep"


def test_comparison_withholds_deltas_for_incompatible_inputs(tmp_path):
    from arena.review_eval.comparison import compare_review_evaluations

    path = dataset_file(tmp_path)
    baseline = run_review_evaluation(path, Reviewer())
    doc = json.loads(path.read_text())
    doc["examples"][0]["relevant_files"]["billing.py"] = "different source"
    path.write_text(json.dumps(doc))
    candidate = run_review_evaluation(path, Reviewer())
    comparison = compare_review_evaluations(baseline, candidate)
    assert not comparison["directional_eligible"]
    assert "dataset_mismatch" in comparison["reasons"]
    assert all(value is None for value in comparison["metric_deltas"].values())
    assert len(comparison["results"]) == 3


def test_comparison_shows_verified_improvements_and_new_false_alarm(tmp_path):
    from arena.review_eval.adjudication import score_review_evaluation
    from arena.review_eval.comparison import compare_review_evaluations

    path = dataset_file(tmp_path)
    baseline = run_review_evaluation(path, Reviewer())
    candidate = run_review_evaluation(
        path, Reviewer(lambda c: [finding()] if "amount2" not in c.diff else [])
    )
    doc = judge(candidate)
    doc["decisions"][1].update(verdict="false_positive", issue_id=None)
    candidate = score_review_evaluation(candidate, doc)
    result = compare_review_evaluations(baseline, candidate)
    assert result["results"][0]["newly_caught_issue_ids"] == ["missing-tax"]
    assert result["candidate"]["aggregate"]["clean_negative_false_alarm_rate"] == 0.5
    assert result["candidate"]["aggregate"]["issue_precision"] == 0.5


def test_report_escapes_reviewer_html(tmp_path):
    from arena.review_eval.comparison import compare_review_evaluations, render_comparison

    path = dataset_file(tmp_path)
    report = run_review_evaluation(
        path, Reviewer(lambda c: [finding('<script>alert("x")</script>')])
    )
    output = tmp_path / "report.html"
    render_comparison(compare_review_evaluations(report, report), output)
    text = output.read_text()
    assert '<script>alert("x")</script>' not in text
    assert "&lt;script&gt;" in text
    assert "Content-Security-Policy" in text


def test_replay_absent_capture_is_unavailable_and_never_an_empty_review(tmp_path):
    from arena.review_eval import load_review_dataset
    from arena.review_eval.artifacts import write_document
    from arena.review_eval.replay import ReplayReviewer
    from arena.review_eval.runner import context_for, input_digest

    path = dataset_file(tmp_path)
    dataset = load_review_dataset(path)
    archive = tmp_path / "replay.json"
    empty = ReviewResult(findings=[], overall_risk="none", review_summary="Recorded empty review")
    write_document(
        archive,
        {
            "schema_version": "1",
            "reviewer": "captured-reviewer",
            "source_ref": "published-records",
            "coverage": "published_findings_only",
            "records": [
                {
                    "input_sha256": input_digest(context_for(dataset.examples[0], "nonce")),
                    "raw_response": empty.model_dump_json(),
                }
            ],
        },
    )
    result = run_review_evaluation(path, ReplayReviewer(archive))
    assert result["aggregate"]["collected_examples"] == 1
    assert result["aggregate"]["unavailable_examples"] == 2
    assert result["aggregate"]["clean_negative_false_alarm_rate"] is None


def test_cli_rejects_external_reviewers_without_execution_optin(tmp_path):
    from typer.testing import CliRunner

    from arena.cli.main import app

    result = CliRunner().invoke(
        app,
        [
            "review-pilot",
            str(dataset_file(tmp_path)),
            "--output-dir",
            str(tmp_path / "pilot"),
            "--baseline",
            "http:http://127.0.0.1:9",
            "--candidate",
            "control:empty",
        ],
    )
    assert result.exit_code != 0
    # CI runners force colour; strip ANSI styling before matching option names.
    assert "allow-reviewer-execution" in re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", result.output)
    assert not (tmp_path / "pilot" / "plan.json").exists()


def test_cli_collect_score_and_compare_without_model_calls(tmp_path):
    from typer.testing import CliRunner

    from arena.cli.main import app

    output = tmp_path / "pilot"
    runner = CliRunner()
    result = runner.invoke(
        app,
        [
            "review-pilot",
            str(dataset_file(tmp_path)),
            "--output-dir",
            str(output),
            "--baseline",
            "control:empty",
            "--candidate",
            "control:empty",
        ],
    )
    assert result.exit_code == 0, result.output
    result = runner.invoke(
        app,
        [
            "review-score",
            str(output / "baseline-01.json"),
            "--template",
            "--output",
            str(tmp_path / "template.json"),
        ],
    )
    assert result.exit_code == 0, result.output
    result = runner.invoke(
        app,
        [
            "review-compare",
            str(output / "baseline-01.json"),
            str(output / "candidate-01.json"),
            "--output",
            str(tmp_path / "comparison.json"),
            "--html",
            str(tmp_path / "comparison.html"),
        ],
    )
    assert result.exit_code == 0, result.output
    comparison = json.loads((tmp_path / "comparison.json").read_text())
    assert "baseline_calibration_reviewer" in comparison["reasons"]


@pytest.mark.parametrize("field", ["input_sha256", "response_sha256", "config_sha256", "findings"])
def test_internally_inconsistent_capture_rejected_even_after_outer_rehash(tmp_path, field):
    from arena.review_eval.adjudication import score_review_evaluation
    from arena.review_eval.artifacts import digest

    report = run_review_evaluation(dataset_file(tmp_path), Reviewer(only_bug))
    if field == "config_sha256":
        report["capture"]["reviewer"][field] = "0" * 64
    elif field == "findings":
        report["capture"]["results"][0][field][0]["summary"] = "Different complaint"
    else:
        report["capture"]["results"][0][field] = "0" * 64
    report["evidence_sha256"] = digest(report["capture"])
    with pytest.raises(ValueError):
        score_review_evaluation(report)


def test_configuration_mutation_retains_all_completed_responses(tmp_path):
    class MutableReviewer(Reviewer):
        def __init__(self):
            super().__init__()
            self.config = {"setting": "initial"}

        def safe_config(self):
            return self.config

        def review(self, context):
            self.config["setting"] = "changed"
            return super().review(context)

    output = tmp_path / "evaluation.json"
    report = run_review_evaluation(dataset_file(tmp_path), MutableReviewer(), output_path=output)
    assert output.is_file()
    assert report["capture"]["reviewer"]["config"] == {"setting": "initial"}
    assert report["capture"]["reviewer"]["config_changed_during_run"]
    assert report["aggregate"]["collected_examples"] == 3
    assert report["aggregate"]["issue_recall"] is None
    assert all(row["raw_response"] for row in report["results"])


def test_inconsistent_adapter_response_is_an_invalid_attempt_instead_of_losing_the_run(tmp_path):
    reviewer = Reviewer()
    reviewer.review = lambda context: ReviewerResponse(
        raw_response="not-json",
        parsed_response=ReviewResult(
            findings=[], overall_risk="none", review_summary="inconsistent"
        ),
    )
    report = run_review_evaluation(dataset_file(tmp_path), reviewer)
    assert report["aggregate"]["invalid_reviewer_outputs"] == 3
    assert all(row["raw_response"] == "not-json" for row in report["results"])


def test_same_pr_multiple_revisions_are_not_independent_examples(tmp_path):
    from arena.review_eval import load_review_dataset

    path = dataset_file(tmp_path)
    doc = json.loads(path.read_text())
    copy = {**doc["examples"][0], "id": "another-revision", "head_revision": "different-head"}
    doc["examples"].append(copy)
    path.write_text(json.dumps(doc))
    with pytest.raises(ValueError, match="multiple ids or revisions"):
        load_review_dataset(path)


def test_dataset_duplicate_json_keys_are_rejected(tmp_path):
    from arena.review_eval import load_review_dataset

    path = tmp_path / "duplicate.json"
    path.write_text('{"schema_version":"1", "schema_version":"1", "examples": []}')
    with pytest.raises(ValueError, match="duplicate key"):
        load_review_dataset(path)


def test_unavailable_context_remains_in_plan_without_calling_reviewer(tmp_path):
    path = dataset_file(tmp_path)
    doc = json.loads(path.read_text())
    doc["examples"][0].update(
        context_status="unavailable",
        context_error="unsupported_context_paths",
        relevant_files={},
        issues=[],
        label_status="uncertain",
        omitted_files=[".github/workflows/build.yml"],
    )
    path.write_text(json.dumps(doc))
    reviewer = Reviewer()
    report = run_review_evaluation(path, reviewer)
    assert len(reviewer.contexts) == 2
    assert report["aggregate"]["attempted_examples"] == 3
    assert report["aggregate"]["unavailable_examples"] == 1
    assert report["results"][0]["reason"] == "unsupported_context_paths"


def test_paired_http_adapters_compare_valid_adjudicated_results(tmp_path):
    import httpx

    from arena.review_eval.adjudication import score_review_evaluation
    from arena.review_eval.artifacts import read_document, write_document
    from arena.review_eval.pilot import refresh_review_pilot, run_review_pilot
    from arena.reviewers.http import HttpReviewer

    def transport(catches_bug):
        def respond(request):
            payload = json.loads(request.content)
            assert set(payload) == {"case_id", "stack", "pr_diff", "relevant_files"}
            findings = [finding()] if catches_bug and "amount0" in payload["pr_diff"] else []
            response = ReviewResult(
                findings=findings, overall_risk="medium", review_summary="HTTP fixture"
            )
            return httpx.Response(200, json=response.model_dump(mode="json"))

        return httpx.MockTransport(respond)

    output = tmp_path / "pilot"
    run_review_pilot(
        dataset_file(tmp_path),
        lambda: HttpReviewer(
            "http://review.invalid/base", style="json", model="baseline", transport=transport(False)
        ),
        lambda: HttpReviewer(
            "http://review.invalid/candidate",
            style="json",
            model="candidate",
            transport=transport(True),
        ),
        output,
    )
    path = output / "candidate-01.json"
    report = read_document(path)
    write_document(path, score_review_evaluation(report, judge(report)))
    result = refresh_review_pilot(output)
    comparison = result["comparisons"][0]
    assert comparison["directional_eligible"]
    assert comparison["metric_deltas"]["issue_recall"] == 1.0
    assert comparison["metric_deltas"]["clean_negative_false_alarm_rate"] == 0.0
    assert result["unique_pr_count"] == 3


def test_context_over_limit_remains_unavailable_instead_of_truncated_or_dropped(tmp_path):
    path = dataset_file(tmp_path)
    doc = json.loads(path.read_text())
    doc["examples"][0]["relevant_files"]["billing.py"] = "x" * (64 * 1024 + 1)
    path.write_text(json.dumps(doc))
    reviewer = Reviewer()
    result = run_review_evaluation(path, reviewer)
    assert len(reviewer.contexts) == 2
    assert result["results"][0]["status"] == "unavailable"
    assert result["results"][0]["reason"] == "review_context_exceeds_limits"
    assert result["aggregate"]["attempted_examples"] == 3


def test_pilot_rejects_reviewers_that_change_configuration_between_trials(tmp_path):
    from arena.review_eval.pilot import run_review_pilot

    next_model = iter(("first", "second"))

    def changing_factory():
        reviewer = Reviewer()
        reviewer.model = next(next_model)
        return reviewer

    output = tmp_path / "pilot"
    with pytest.raises(ValueError, match="identical across trials"):
        run_review_pilot(dataset_file(tmp_path), changing_factory, Reviewer, output, trials=2)
    assert not output.exists()


def test_frozen_plan_policy_must_match_saved_evaluation(tmp_path):
    from arena.review_eval.artifacts import digest, read_document, write_document
    from arena.review_eval.pilot import refresh_review_pilot, run_review_pilot

    output = tmp_path / "pilot"
    run_review_pilot(dataset_file(tmp_path), Reviewer, Reviewer, output)
    saved = read_document(output / "plan.json")
    saved["plan"]["context_policy"] = "different-policy"
    saved["sha256"] = digest(saved["plan"])
    write_document(output / "plan.json", saved)
    for arm in ("baseline", "candidate"):
        path = output / f"{arm}-01.json"
        report = read_document(path)
        report["capture"]["plan_sha256"] = saved["sha256"]
        report["evidence_sha256"] = digest(report["capture"])
        write_document(path, report)
    with pytest.raises(ValueError, match="frozen pilot plan"):
        refresh_review_pilot(output)


def test_replay_scores_cannot_be_presented_as_a_fresh_model_comparison(tmp_path):
    from arena.review_eval import load_review_dataset
    from arena.review_eval.artifacts import write_document
    from arena.review_eval.comparison import compare_review_evaluations
    from arena.review_eval.replay import ReplayReviewer
    from arena.review_eval.runner import context_for, input_digest

    path = dataset_file(tmp_path)
    dataset = load_review_dataset(path)
    archive = tmp_path / "replay.json"
    empty = ReviewResult(findings=[], overall_risk="none", review_summary="Recorded empty review")
    write_document(
        archive,
        {
            "schema_version": "1",
            "reviewer": "captured-reviewer",
            "source_ref": "published-records",
            "coverage": "complete",
            "records": [
                {
                    "input_sha256": input_digest(context_for(e, "nonce")),
                    "raw_response": empty.model_dump_json(),
                }
                for e in dataset.examples
            ],
        },
    )
    result = run_review_evaluation(path, ReplayReviewer(archive))
    comparison = compare_review_evaluations(result, result)
    assert comparison["baseline"]["aggregate"]["issue_recall"] == 0.0
    assert not comparison["directional_eligible"]
    assert "baseline_historical_replay_not_fresh_measurement" in comparison["reasons"]


def test_mixed_replay_and_new_collection_are_labeled_per_arm(tmp_path):
    from arena.review_eval.comparison import compare_review_evaluations, render_comparison

    path = dataset_file(tmp_path)
    historical = Reviewer()
    historical.safe_config = lambda: {"measurement_kind": "replay"}
    baseline = run_review_evaluation(path, historical)
    candidate = run_review_evaluation(path, Reviewer())
    output = tmp_path / "mixed.html"
    render_comparison(compare_review_evaluations(baseline, candidate), output)
    text = output.read_text()
    assert "Mixed review sources" in text
    assert "baseline: historical replay; candidate: newly collected reviews" in text
    assert "No fresh model calls were made" not in text
    assert text.count("Reconstructed finding response") == 3
    assert text.count("Captured response") == 3
