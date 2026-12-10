import json
from pathlib import Path

from arena.core.models import Finding, ReviewerResponse, ReviewResult
from arena.review_eval import load_review_dataset, run_review_evaluation
from arena.review_eval.adjudication import adjudication_template, score_review_evaluation
from arena.reviewers.base import BaseReviewer


class _Reviewer(BaseReviewer):
    name = "test-reviewer"
    model = "fixture"
    oracle_reachable = False

    def __init__(self, findings_by_case):
        self.findings_by_case = findings_by_case
        self.contexts = []

    def review(self, context):
        self.contexts.append(context)
        finding = self.findings_by_case.get("first" if "counter" in context.diff else "second")
        findings = [finding] if finding else []
        return ReviewerResponse(
            raw_response=json.dumps(
                {
                    "findings": [item.model_dump(mode="json") for item in findings],
                    "overall_risk": "medium",
                    "review_summary": "fixture review",
                }
            ),
            parsed_response=ReviewResult(
                findings=findings,
                overall_risk="medium",
                review_summary="fixture review",
            ),
        )


def _dataset(path: Path, *, clean_false_positive: bool = False) -> Path:
    common = {
        "repository": "acme/widgets",
        "base_revision": "base-sha",
        "head_revision": "head-sha",
        "stack": ["python"],
        "label_provenance": {
            "adjudicator": "reviewer-a",
            "adjudicated_at": "2026-01-02",
            "method": "dual_review_consensus",
            "source_ref": "label-batch-1",
        },
    }
    document = {
        "schema_version": "1",
        "examples": [
            {
                **common,
                "id": "pr-001",
                "pull_request": 1,
                "title": "Fix a counter",
                "diff": "--- a/app.py\n+++ b/app.py\n@@ -1 +1 @@\n-old\n+counter\n",
                "relevant_files": {"app.py": "old\n"},
                "issues": [
                    {
                        "id": "issue-1",
                        "file": "app.py",
                        "line_start": 1,
                        "line_end": 1,
                        "summary": "The counter is wrong.",
                        "severity": "high",
                    }
                ],
                "clean_negative": False,
            },
            {
                **common,
                "id": "pr-002",
                "pull_request": 2,
                "title": "Rename a local",
                "diff": "--- a/app.py\n+++ b/app.py\n@@ -1 +1 @@\n-old\n+new\n",
                "relevant_files": {"app.py": "old\n"},
                "issues": [],
                "clean_negative": True,
            },
        ],
    }
    if clean_false_positive:
        document["examples"][1]["issues"] = [
            {
                "id": "false-1",
                "file": "app.py",
                "line_start": 1,
                "line_end": 1,
                "summary": "Invented issue.",
                "severity": "low",
            }
        ]
        document["examples"][1]["clean_negative"] = False
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


def _finding() -> Finding:
    return Finding(
        title="Wrong counter",
        summary="The counter is wrong.",
        category="correctness",
        severity="high",
        file="app.py",
        line_start=1,
        line_end=1,
        evidence="The changed line uses the old value.",
        confidence=0.9,
    )


def _adjudicate_fixture(report, verdict):
    document = adjudication_template(report)
    document.update(assessor="fixture-assessor", method="human_review")
    for decision in document["decisions"]:
        decision.update(
            verdict=verdict,
            issue_id="issue-1" if verdict == "known_issue" else None,
            rationale="Fixture judgment of the described issue.",
            evidence="The fixture source supports this verdict.",
        )
    return score_review_evaluation(report, json.loads(json.dumps(document)))


def test_generic_empty_control_can_evaluate_arbitrary_pr_ids(tmp_path):
    from arena.core.registry import create_reviewer

    dataset = _dataset(tmp_path / "dataset.json")
    report = run_review_evaluation(dataset, create_reviewer("control:empty"))

    assert report["results"][0]["false_negative_ids"] == ["issue-1"]
    assert report["aggregate"]["clean_negative_false_alarm_rate"] == 0.0


def test_review_evaluation_reports_issue_quality_and_clean_negatives(tmp_path):
    dataset = _dataset(tmp_path / "dataset.json")
    loaded = load_review_dataset(dataset)
    reviewer = _Reviewer({"first": _finding()})
    report = run_review_evaluation(dataset, reviewer)
    report = _adjudicate_fixture(report, "known_issue")

    assert loaded.examples[0].issues[0].id == "issue-1"
    assert report["aggregate"]["issue_recall"] == 1.0
    assert report["aggregate"]["issue_precision"] == 1.0
    assert report["aggregate"]["clean_negative_false_alarm_rate"] == 0.0
    assert report["results"][0]["matched_count"] == 1
    assert not hasattr(reviewer.contexts[0], "ground_truth")
    assert "pr-001" not in reviewer.contexts[0].case.id
    assert reviewer.contexts[0].reviewer_case_id == reviewer.contexts[0].case.id


def test_review_evaluation_counts_clean_negative_false_alarm(tmp_path):
    dataset = _dataset(tmp_path / "dataset.json")
    reviewer = _Reviewer({"second": _finding()})
    report = run_review_evaluation(dataset, reviewer)
    report = _adjudicate_fixture(report, "false_positive")

    assert report["aggregate"]["clean_negative_count"] == 1
    assert report["aggregate"]["clean_negative_false_alarm_rate"] == 1.0
    assert report["results"][1]["false_positive_count"] == 1


def test_review_evaluation_counts_invalid_reviewer_outputs_as_misses(tmp_path):
    dataset = _dataset(tmp_path / "dataset.json")
    reviewer = _Reviewer({})
    reviewer.review = lambda context: (_ for _ in ()).throw(RuntimeError("boom"))
    report = run_review_evaluation(dataset, reviewer)

    assert report["aggregate"]["evaluated_examples"] == 2
    assert report["aggregate"]["invalid_reviewer_outputs"] == 2
    assert report["aggregate"]["issue_recall"] is None
    assert report["results"][0]["false_negative_ids"] == ["issue-1"]
    assert report["status"] == "pilot_requires_external_replication"


def test_review_evaluation_does_not_score_unparseable_output_as_clean(tmp_path):
    dataset = _dataset(tmp_path / "dataset.json")
    reviewer = _Reviewer({})
    reviewer.review = lambda context: ReviewerResponse(
        raw_response="not-json", parsed_response=None, invalid_output=True
    )
    report = run_review_evaluation(dataset, reviewer)

    assert report["aggregate"]["clean_negative_false_alarm_rate"] is None
    assert report["aggregate"]["invalid_reviewer_outputs"] == 2
    assert report["results"][1]["status"] == "invalid"


def test_review_dataset_rejects_unlabelled_empty_example(tmp_path):
    dataset = _dataset(tmp_path / "dataset.json")
    payload = json.loads(dataset.read_text(encoding="utf-8"))
    payload["examples"][1]["clean_negative"] = False
    dataset.write_text(json.dumps(payload), encoding="utf-8")

    try:
        load_review_dataset(dataset)
    except ValueError as exc:
        assert "adjudicated" in str(exc)
    else:
        raise AssertionError("unlabelled example was accepted")
