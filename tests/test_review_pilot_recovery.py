"""Interrupted collection retains every planned review without repeating a call."""

import json

import pytest
from typer.testing import CliRunner

from arena.cli.main import app
from arena.review_eval.artifacts import digest, read_document, write_document
from arena.review_eval.pilot import run_review_pilot
from arena.review_eval.recovery import recover_review_pilot, write_checkpoint
from tests.test_review_pilot import Reviewer, dataset_file


def manifest(directory):
    return {
        str(p.relative_to(directory)): p.read_bytes() for p in directory.rglob("*") if p.is_file()
    }


def interrupted(tmp_path):
    source = tmp_path / "interrupted"
    calls = []

    def review(context):
        calls.append(context)
        if len(calls) == 3:
            raise KeyboardInterrupt("simulated interruption")
        return []

    with pytest.raises(KeyboardInterrupt):
        run_review_pilot(
            dataset_file(tmp_path),
            lambda: Reviewer(review),
            lambda: Reviewer(review),
            source,
            trials=2,
        )
    return source, calls


def test_recovery_keeps_complete_population_and_never_retries_calls(tmp_path, monkeypatch):
    source, calls = interrupted(tmp_path)
    before = manifest(source)

    def forbidden(*args, **kwargs):
        raise AssertionError("recovery must never invoke a reviewer")

    monkeypatch.setattr(Reviewer, "review", forbidden)
    report = recover_review_pilot(source, tmp_path / "recovered")
    assert report["planned_calls"] == 12 and report["trial_count"] == 2
    sides = [
        side
        for comparison in report["comparisons"]
        for side in (comparison["baseline"], comparison["candidate"])
    ]
    assert sum(side["aggregate"]["collected_examples"] for side in sides) == 2
    assert sum(side["aggregate"]["unavailable_examples"] for side in sides) == 10
    assert all(not comparison["directional_eligible"] for comparison in report["comparisons"])
    assert all(side["aggregate"]["issue_precision"] is None for side in sides)
    assert manifest(source) == before and len(calls) == 3
    recovery = read_document(tmp_path / "recovered/recovery.json")
    assert not recovery["execution_performed"]
    assert len(recovery["unavailable_unrecorded_attempts"]) == 10
    for path in source.glob("*.partial.json"):
        saved = read_document(path)["capture"]
        exported = read_document(tmp_path / "recovered" / path.name.replace(".partial", ""))[
            "capture"
        ]
        assert all(row in exported["results"] for row in saved["results"])


@pytest.mark.parametrize(
    "fault", ["plan_binding", "trial", "unknown", "response", "legacy", "missing", "symlink"]
)
def test_corrupted_checkpoints_cannot_be_recovered_or_change_source(tmp_path, fault):
    source, _ = interrupted(tmp_path)
    path = next(p for p in source.glob("*.partial.json") if read_document(p)["capture"]["results"])
    saved = read_document(path)
    if fault == "plan_binding":
        saved["capture"]["plan_sha256"] = "0" * 64
    elif fault == "trial":
        saved["capture"]["trial"] = 10
    elif fault == "unknown":
        saved["capture"]["results"][0]["id"] = "outside-plan"
    elif fault == "response":
        saved["capture"]["results"][0]["raw_response"] = "changed response"
    if fault in {"plan_binding", "trial", "unknown", "response"}:
        saved["sha256"] = digest(saved["capture"])
        write_document(path, saved)
    elif fault == "legacy":
        write_document(path, {"pr-0": saved["capture"]["results"][0]})
    elif fault == "missing":
        path.unlink()
    else:
        outside = tmp_path / "outside.json"
        outside.write_bytes(path.read_bytes())
        path.unlink()
        path.symlink_to(outside)
    before = manifest(source)
    with pytest.raises(ValueError):
        recover_review_pilot(source, tmp_path / "no-output")
    assert not (tmp_path / "no-output").exists() and manifest(source) == before


def test_complete_capture_evidence_survives_recovery_and_output_is_never_reused(tmp_path):
    source = tmp_path / "complete"
    run_review_pilot(dataset_file(tmp_path), Reviewer, Reviewer, source)
    before = manifest(source)
    output = tmp_path / "copy"
    recover_review_pilot(source, output)
    assert (
        read_document(source / "baseline-01.json")["evidence_sha256"]
        == read_document(output / "baseline-01.json")["evidence_sha256"]
    )
    copied = manifest(output)
    with pytest.raises(ValueError, match="new output"):
        recover_review_pilot(source, output)
    with pytest.raises(ValueError, match="outside"):
        recover_review_pilot(source, source / "nested")
    assert manifest(source) == before and manifest(output) == copied


def test_checkpoint_storage_failure_preserves_previous_capture(tmp_path, monkeypatch):
    import arena.review_eval.recovery as recovery

    path = tmp_path / "checkpoint.json"
    write_checkpoint(path, {"original": True})
    before = path.read_bytes()

    def fail(*args):
        raise OSError("simulated storage failure")

    monkeypatch.setattr(recovery.os, "replace", fail)
    with pytest.raises(OSError):
        write_checkpoint(path, {"new": True})
    assert path.read_bytes() == before and sorted(p.name for p in tmp_path.iterdir()) == [
        "checkpoint.json"
    ]


def test_cli_recovers_without_execution_optin(tmp_path):
    source, _ = interrupted(tmp_path)
    result = CliRunner().invoke(
        app, ["review-pilot-recover", str(source), "--output-dir", str(tmp_path / "output")]
    )
    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["planned_calls"] == 12


def test_valid_adjudicated_scores_survive_export_without_reviewer_calls(tmp_path, monkeypatch):
    import httpx

    from arena.core.models import ReviewResult
    from arena.review_eval.adjudication import score_review_evaluation
    from arena.reviewers.http import HttpReviewer
    from tests.test_review_pilot import finding, judge

    def factory():
        def respond(request):
            payload = json.loads(request.content)
            review = ReviewResult(
                findings=[finding()] if "amount0" in payload["pr_diff"] else [],
                overall_risk="medium",
                review_summary="Calibration",
            )
            return httpx.Response(200, json=review.model_dump(mode="json"))

        return HttpReviewer(
            "http://review.invalid", style="json", transport=httpx.MockTransport(respond)
        )

    source = tmp_path / "complete"
    run_review_pilot(dataset_file(tmp_path), factory, factory, source)
    for arm in ["baseline", "candidate"]:
        path = source / f"{arm}-01.json"
        report = read_document(path)
        write_document(path, score_review_evaluation(report, judge(report)))

    def forbidden(*args, **kwargs):
        raise AssertionError("no collection during recovery")

    monkeypatch.setattr(HttpReviewer, "review", forbidden)
    result = recover_review_pilot(source, tmp_path / "export")
    trial = result["comparisons"][0]
    assert trial["directional_eligible"]
    assert trial["baseline"]["aggregate"]["issue_precision"] == 1.0
    assert trial["candidate"]["aggregate"]["issue_recall"] == 1.0


def test_completed_file_cannot_hide_a_conflicting_checkpoint(tmp_path):
    source = tmp_path / "complete"
    run_review_pilot(dataset_file(tmp_path), Reviewer, Reviewer, source)
    report = read_document(source / "baseline-01.json")
    report["capture"]["created_at"] = "different"
    write_checkpoint(source / "baseline-01.partial.json", report["capture"])
    with pytest.raises(ValueError, match="conflicts"):
        recover_review_pilot(source, tmp_path / "export")
    assert not (tmp_path / "export").exists()


def test_invalid_finding_judgment_is_rejected_before_output(tmp_path):
    from tests.test_review_pilot import finding

    source = tmp_path / "complete"
    run_review_pilot(
        dataset_file(tmp_path), lambda: Reviewer(lambda context: [finding()]), Reviewer, source
    )
    sidecar = source / "baseline-01.adjudication.json"
    judgments = read_document(sidecar)
    judgments["decisions"][0]["finding_sha256"] = "0" * 64
    write_document(sidecar, judgments)
    before = manifest(source)
    with pytest.raises(ValueError):
        recover_review_pilot(source, tmp_path / "export")
    assert not (tmp_path / "export").exists() and manifest(source) == before


@pytest.mark.parametrize("suffix", [".json", ".adjudication.json"])
def test_interrupted_finalization_leaves_recoverable_checkpoint(tmp_path, monkeypatch, suffix):
    import arena.review_eval.artifacts as artifacts

    source = tmp_path / "interrupted-finalization"
    original = artifacts.os.replace

    def replace(temporary, target):
        if target.name == f"baseline-01{suffix}":
            raise OSError("simulated finalization failure")
        return original(temporary, target)

    with monkeypatch.context() as scoped:
        scoped.setattr(artifacts.os, "replace", replace)
        with pytest.raises(OSError, match="finalization"):
            run_review_pilot(dataset_file(tmp_path), Reviewer, Reviewer, source)
    assert (source / "baseline-01.partial.json").is_file()
    assert not (source / f"baseline-01{suffix}").exists()
    before = manifest(source)
    report = recover_review_pilot(source, tmp_path / "export-finalization")
    assert report["planned_calls"] == 6
    assert manifest(source) == before


def test_document_replacement_failure_preserves_previous_bytes(tmp_path, monkeypatch):
    import arena.review_eval.artifacts as artifacts

    path = tmp_path / "previous.json"
    write_document(path, {"original": True})
    before = path.read_bytes()

    def fail(*args):
        raise OSError("simulated replacement failure")

    monkeypatch.setattr(artifacts.os, "replace", fail)
    with pytest.raises(OSError):
        write_document(path, {"changed": True})
    assert path.read_bytes() == before
    assert [p.name for p in tmp_path.iterdir()] == [path.name]
