"""Read-only dashboard integration and frozen-pilot validation."""

import hashlib

import pytest
from fastapi.testclient import TestClient

from arena.review_eval.artifacts import read_document, write_document
from arena.review_eval.pilot import refresh_review_pilot, run_review_pilot
from arena.server.main import app
from tests.test_review_pilot import Reviewer, dataset_file


def pilot(tmp_path, trials=1):
    directory = tmp_path / "pilot"
    run_review_pilot(dataset_file(tmp_path), Reviewer, Reviewer, directory, trials=trials)
    return directory


def manifest(directory):
    return {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in directory.iterdir()
        if p.is_file()
    }


def test_refresh_keeps_existing_reports_when_a_later_trial_is_missing(tmp_path):
    directory = pilot(tmp_path, trials=2)
    owner_report = directory / "comparison-01.html"
    owner_report.write_text("Existing report must survive an invalid refresh.")
    (directory / "candidate-02.json").unlink()
    before = manifest(directory)
    with pytest.raises(ValueError, match="missing planned evaluation"):
        refresh_review_pilot(directory)
    assert manifest(directory) == before


def test_api_recomputes_scores_without_changing_pilot_files(tmp_path, monkeypatch):
    directory = pilot(tmp_path)
    forged = read_document(directory / "pilot.json")
    forged.update(status="descriptive_pilot", planned_calls=0)
    write_document(directory / "pilot.json", forged)
    capture = read_document(directory / "baseline-01.json")
    capture["aggregate"]["issue_precision"] = 1.0
    write_document(directory / "baseline-01.json", capture)
    monkeypatch.setenv("ARENA_REVIEW_PILOT_DIR", str(directory))
    before = manifest(directory)
    response = TestClient(app).get("/review-pilot")
    assert response.status_code == 200
    result = response.json()
    assert result["status"] == "inconclusive"
    assert result["planned_calls"] == 6
    assert result["comparisons"][0]["baseline"]["aggregate"]["issue_precision"] is None
    assert response.headers["cache-control"] == "no-store"
    assert manifest(directory) == before


def test_api_requires_the_existing_read_token(tmp_path, monkeypatch):
    directory = pilot(tmp_path)
    monkeypatch.setenv("ARENA_REVIEW_PILOT_DIR", str(directory))
    monkeypatch.setenv("ARENA_READ_API_TOKEN", "local-test-token")
    client = TestClient(app)
    assert client.get("/review-pilot").status_code == 401
    assert client.get("/review-pilot", headers={"x-arena-read-token": "wrong"}).status_code == 401
    assert (
        client.get("/review-pilot", headers={"x-arena-read-token": "local-test-token"}).status_code
        == 200
    )


def test_api_needs_explicit_configuration_and_has_no_write_endpoint(monkeypatch):
    monkeypatch.delenv("ARENA_REVIEW_PILOT_DIR", raising=False)
    client = TestClient(app)
    assert client.get("/review-pilot").status_code == 404
    assert client.get("/review-pilot", params={"path": "/private/tmp"}).status_code == 404
    assert client.post("/review-pilot", json={}).status_code == 405


@pytest.mark.parametrize("fault", ["missing", "capture", "plan", "symlink"])
def test_api_rejects_incomplete_or_changed_evidence(tmp_path, monkeypatch, fault):
    directory = pilot(tmp_path, trials=2)
    path = directory / "candidate-02.json"
    if fault == "missing":
        path.unlink()
    elif fault == "capture":
        document = read_document(path)
        document["capture"]["results"].pop()
        write_document(path, document)
    elif fault == "plan":
        document = read_document(directory / "plan.json")
        document["plan"]["trials"] = 1
        write_document(directory / "plan.json", document)
    else:
        outside = tmp_path / "outside.json"
        outside.write_bytes(path.read_bytes())
        path.unlink()
        path.symlink_to(outside)
    monkeypatch.setenv("ARENA_REVIEW_PILOT_DIR", str(directory))
    response = TestClient(app).get("/review-pilot")
    assert response.status_code == 409
    assert str(tmp_path) not in response.text


@pytest.mark.parametrize(
    "fault",
    [
        "zero_trials",
        "boolean_trials",
        "repeated_ids",
        "calls",
        "missing_step",
        "repeated_step",
        "one_arm",
        "outside_trial",
    ],
)
def test_plan_population_cannot_shrink_or_duplicate_after_rehashing(tmp_path, monkeypatch, fault):
    from arena.review_eval.artifacts import digest
    from arena.review_eval.pilot import load_review_pilot

    directory = pilot(tmp_path, trials=2)
    saved = read_document(directory / "plan.json")
    plan = saved["plan"]
    if fault == "zero_trials":
        plan["trials"] = 0
    elif fault == "boolean_trials":
        plan["trials"] = True
    elif fault == "repeated_ids":
        plan["example_ids"].append(plan["example_ids"][0])
    elif fault == "calls":
        plan["planned_calls"] -= 2
    elif fault == "missing_step":
        plan["schedule"].pop()
    elif fault == "repeated_step":
        plan["schedule"][1] = plan["schedule"][0]
    elif fault == "one_arm":
        plan["schedule"][0]["order"] = ["baseline", "baseline"]
    else:
        plan["schedule"][0]["trial"] = 3
    saved["sha256"] = digest(plan)
    write_document(directory / "plan.json", saved)
    with pytest.raises(ValueError, match="frozen pilot plan"):
        load_review_pilot(directory)


def test_pilot_capture_budget_is_combined_across_trials(tmp_path, monkeypatch):
    from arena.core import limits
    from arena.review_eval.pilot import load_review_pilot

    directory = pilot(tmp_path, trials=2)
    monkeypatch.setattr(
        limits, "REVIEW_DATASET_BYTES", (directory / "plan.json").stat().st_size + 1
    )
    with pytest.raises(ValueError, match="combined pilot captures"):
        load_review_pilot(directory)


def test_api_keeps_invalid_and_unavailable_attempts_visible(tmp_path, monkeypatch):
    from arena.core.models import ReviewerResponse
    from arena.review_eval.replay import ReviewUnavailable

    class Invalid(Reviewer):
        def review(self, context):
            return ReviewerResponse(
                raw_response="invalid", parse_status="invalid", invalid_output=True
            )

    class Unavailable(Reviewer):
        def review(self, context):
            raise ReviewUnavailable("backend unavailable")

    directory = tmp_path / "pilot"
    run_review_pilot(dataset_file(tmp_path), Invalid, Unavailable, directory)
    monkeypatch.setenv("ARENA_REVIEW_PILOT_DIR", str(directory))
    result = TestClient(app).get("/review-pilot").json()
    assert result["planned_calls"] == 6
    trial = result["comparisons"][0]
    assert len(trial["results"]) == 3
    assert all(row["baseline"]["status"] == "invalid" for row in trial["results"])
    assert all(row["candidate"]["status"] == "unavailable" for row in trial["results"])
    assert trial["baseline"]["aggregate"]["invalid_reviewer_outputs"] == 3
    assert trial["candidate"]["aggregate"]["unavailable_examples"] == 3
    assert trial["metric_deltas"]["issue_precision"] is None


def test_api_preserves_valid_paired_scores_without_invoking_reviewers(tmp_path, monkeypatch):
    import httpx

    from arena.core.models import ReviewResult
    from arena.review_eval.adjudication import score_review_evaluation
    from arena.reviewers.http import HttpReviewer
    from tests.test_review_pilot import finding, judge

    def factory(catches_bug):
        def respond(request):
            import json

            payload = json.loads(request.content)
            findings = [finding()] if catches_bug and "amount0" in payload["pr_diff"] else []
            review = ReviewResult(
                findings=findings, overall_risk="medium", review_summary="Test transport"
            )
            return httpx.Response(200, json=review.model_dump(mode="json"))

        return HttpReviewer(
            "http://review.invalid",
            style="json",
            model=str(catches_bug),
            transport=httpx.MockTransport(respond),
        )

    directory = tmp_path / "pilot"
    run_review_pilot(
        dataset_file(tmp_path), lambda: factory(False), lambda: factory(True), directory
    )
    for arm in ("baseline", "candidate"):
        path = directory / f"{arm}-01.json"
        report = read_document(path)
        write_document(path, score_review_evaluation(report, judge(report)))
    monkeypatch.setenv("ARENA_REVIEW_PILOT_DIR", str(directory))

    def forbidden(*args, **kwargs):
        raise AssertionError("A read-only request must never invoke a reviewer")

    monkeypatch.setattr("arena.review_eval.pilot.run_review_pilot", forbidden)
    monkeypatch.setattr(HttpReviewer, "review", forbidden)
    before = manifest(directory)
    result = TestClient(app).get("/review-pilot").json()
    trial = result["comparisons"][0]
    assert trial["directional_eligible"]
    assert trial["candidate"]["aggregate"]["issue_precision"] == 1.0
    assert trial["candidate"]["aggregate"]["issue_recall"] == 1.0
    assert trial["metric_deltas"]["issue_recall"] == 1.0
    assert manifest(directory) == before


def test_api_retains_every_trial_without_recounting_unique_prs(tmp_path, monkeypatch):
    directory = pilot(tmp_path, trials=2)
    monkeypatch.setenv("ARENA_REVIEW_PILOT_DIR", str(directory))
    result = TestClient(app).get("/review-pilot").json()
    assert result["trial_count"] == 2
    assert result["unique_pr_count"] == 3
    assert result["planned_calls"] == 12
    assert len(result["comparisons"]) == 2
    assert all(len(trial["results"]) == 3 for trial in result["comparisons"])


@pytest.mark.parametrize("fault", ["raw_response", "config", "reason"])
def test_malformed_capture_field_types_are_invalid_evidence(tmp_path, monkeypatch, fault):
    from arena.review_eval.artifacts import digest

    directory = pilot(tmp_path)
    path = directory / "baseline-01.json"
    report = read_document(path)
    if fault == "config":
        report["capture"]["reviewer"]["config"] = []
        report["capture"]["reviewer"]["config_sha256"] = digest([])
    else:
        report["capture"]["results"][0][fault] = (
            17 if fault == "raw_response" else {"invalid": True}
        )
    report["evidence_sha256"] = digest(report["capture"])
    write_document(path, report)
    monkeypatch.setenv("ARENA_REVIEW_PILOT_DIR", str(directory))
    response = TestClient(app, raise_server_exceptions=False).get("/review-pilot")
    assert response.status_code == 409
    assert str(tmp_path) not in response.text


@pytest.mark.parametrize("judgments", [[], 17, True, "invalid"])
def test_malformed_adjudication_types_are_invalid_evidence(tmp_path, monkeypatch, judgments):
    directory = pilot(tmp_path)
    path = directory / "baseline-01.json"
    report = read_document(path)
    report["adjudication"] = judgments
    write_document(path, report)
    monkeypatch.setenv("ARENA_REVIEW_PILOT_DIR", str(directory))
    response = TestClient(app, raise_server_exceptions=False).get("/review-pilot")
    assert response.status_code == 409
