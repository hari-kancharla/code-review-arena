import base64
import hashlib
import json
import re
import shutil
import subprocess
from copy import deepcopy
from pathlib import Path

import pytest
from typer.testing import CliRunner

from arena.cli.main import app
from arena.review_eval import run_review_evaluation
from arena.review_eval.adjudication import adjudication_template
from arena.review_eval.artifacts import digest, read_document, write_document
from arena.review_eval.workbench import (
    _document,
    create_workbench,
    import_workbench_judgments,
    judgment_agreement,
)
from tests.test_review_pilot import Reviewer, dataset_file, finding


def captures(tmp_path):
    dataset = dataset_file(tmp_path)
    first = Reviewer(lambda c: [finding()] if "amount0" in c.diff else [])
    first.model = "private-baseline-model"
    second = Reviewer(
        lambda c: [finding(), finding("Invoice omits the same tax.")] if "amount0" in c.diff else []
    )
    second.model = "private-candidate-model"
    reports = [run_review_evaluation(dataset, r) for r in (first, second)]
    paths = []
    for index, report in enumerate(reports):
        path = tmp_path / f"source-{index}.json"
        write_document(path, report)
        paths.append(path)
    return paths, reports


def assignment(tmp_path):
    paths, reports = captures(tmp_path)
    output = tmp_path / "workbench"
    create_workbench(paths, output, seed=7)
    public, bindings = _document(reports, 7)
    export = {
        "schema": "arena.review-workbench-judgments/1",
        "workbench_sha256": digest(public),
        "assessor": "calibration-assessor",
        "method": "calibration",
        "assessed_at": "2026-10-19",
        "decisions": [],
    }
    return output, paths, reports, public, bindings, export


def decision(item_id, verdict="known_issue", **kwargs):
    return {
        "item_id": item_id,
        "verdict": verdict,
        "issue_id": "missing-tax" if verdict == "known_issue" else None,
        "duplicate_of": None,
        "rationale": "Checked the exact cause and consequence.",
        "evidence": "billing.py and the calibration regression establish the defect.",
        **kwargs,
    }


def test_workbench_withholds_identities_and_retains_empty_reviews(tmp_path):
    output, paths, _, public, _, _ = assignment(tmp_path)
    html = (output / "public/index.html").read_text()
    assert "private-baseline-model" not in html
    assert "private-candidate-model" not in html
    assert "example/billing" in html  # source provenance stays available to the assessor
    assert "source-0.json" not in html
    assert public["planned_review_count"] == 6
    assert public["unique_pr_count"] == 3
    assert public["finding_count"] == 3
    assert sum(a["finding_count"] == 0 for a in public["attempts"]) == 4
    assert all(path.exists() for path in paths)


def test_assignment_is_reproducible_and_seed_changes_order(tmp_path):
    _, reports = captures(tmp_path)
    first, _ = _document(reports, 7)
    repeated, _ = _document(reports, 7)
    other, _ = _document(reports, 12)
    assert first == repeated
    assert digest(first) != digest(other)
    assert first["finding_count"] == other["finding_count"]


def test_default_assignment_uses_a_private_random_seed(tmp_path):
    paths, _ = captures(tmp_path)
    create_workbench(paths, tmp_path / "one")
    create_workbench(paths, tmp_path / "two")
    first = read_document(tmp_path / "one/workbench.json")
    second = read_document(tmp_path / "two/workbench.json")
    assert first["seed"] != second["seed"]
    assert first["public_sha256"] != second["public_sha256"]
    assert str(first["seed"]) not in (tmp_path / "one/public/index.html").read_text()


def test_combined_capture_size_is_bounded_before_loading(tmp_path, monkeypatch):
    from arena.core import limits

    paths, _ = captures(tmp_path)
    monkeypatch.setattr(limits, "REVIEW_DATASET_BYTES", 1)
    with pytest.raises(ValueError, match="combined.*byte limit"):
        create_workbench(paths, tmp_path / "ui")
    assert not (tmp_path / "ui").exists()


def test_invalid_and_unavailable_attempts_stay_in_the_population(tmp_path):
    paths, reports = captures(tmp_path)
    reports[0]["capture"]["results"][1].update(
        status="unavailable", raw_response=None, response_sha256=None, findings=[]
    )
    reports[0]["evidence_sha256"] = digest(reports[0]["capture"])
    write_document(paths[0], reports[0])
    document, _ = _document(reports, 7)
    assert document["planned_review_count"] == 6
    assert document["statuses"]["unavailable"] == 1


def test_data_cannot_close_script_blocks_or_replace_template_markers(tmp_path):
    dataset = dataset_file(tmp_path)
    document = read_document(dataset)
    marker = '</script><img src=x onerror="alert(1)">__SCRIPT____DIGEST____DATE__'
    document["examples"][0]["diff"] += marker
    write_document(dataset, document)
    report = run_review_evaluation(dataset, Reviewer())
    source = tmp_path / "capture.json"
    write_document(source, report)
    create_workbench([source], tmp_path / "workbench")
    html = (tmp_path / "workbench/public/index.html").read_text()
    encoded = re.search(r'id="workbench-data">(.*?)</script>', html).group(1)
    public = json.loads(encoded)
    assert any(marker in context["diff"] for context in public["contexts"])
    assert "</script><img" not in html
    assert "\\u003c/script>" in html
    script = re.search(r"<script>(.*?)</script>", html, re.DOTALL).group(1)
    expected = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
    assert f"script-src 'sha256-{expected}'" in html


def test_import_rescores_copies_and_preserves_all_original_evidence(tmp_path):
    output, paths, reports, _, bindings, export = assignment(tmp_path)
    hashes = [p.read_bytes() for p in paths]
    item = next(i for i, (source, _, _) in bindings.items() if source == 0)
    export["decisions"] = [decision(item)]
    judgments = tmp_path / "judgments.json"
    write_document(judgments, export)
    summary = import_workbench_judgments(output, judgments, tmp_path / "scored")
    assert summary["decisions_received"] == 1
    assert summary["findings_without_decisions"] == 2
    for index, original in enumerate(reports):
        scored = read_document(tmp_path / f"scored/scored-{index + 1:02}.json")
        assert scored["capture"] == original["capture"]
        assert scored["evidence_sha256"] == original["evidence_sha256"]
        assert len(scored["results"]) == 3
        assert scored["quality_status"] != "complete"
    assert [p.read_bytes() for p in paths] == hashes


def test_duplicate_target_is_bound_to_the_original_review(tmp_path):
    output, _, _, _, bindings, export = assignment(tmp_path)
    first = next(i for i, (s, _, _) in bindings.items() if s == 0)
    second = next(i for i, (s, _, _) in bindings.items() if s == 1)
    export["decisions"] = [decision(first), decision(second, "duplicate", duplicate_of=first)]
    path = tmp_path / "decisions.json"
    write_document(path, export)
    with pytest.raises(ValueError, match="same original review"):
        import_workbench_judgments(output, path, tmp_path / "scored")
    assert not (tmp_path / "scored").exists()


def test_valid_duplicate_maps_opaque_target_back_to_its_finding_index(tmp_path):
    output, _, _, _, bindings, export = assignment(tmp_path)
    targets = {index: item for item, (source, _, index) in bindings.items() if source == 1}
    export["decisions"] = [
        decision(targets[0]),
        decision(targets[1], "duplicate", duplicate_of=targets[0]),
    ]
    path = tmp_path / "decisions.json"
    write_document(path, export)
    import_workbench_judgments(output, path, tmp_path / "scored")
    judgments = read_document(tmp_path / "scored/judgments-02.json")
    assert judgments["decisions"][1]["duplicate_of"] == 0


@pytest.mark.parametrize(
    "fault", ["unknown", "duplicate", "other_workbench", "unknown_issue", "pending_credit"]
)
def test_invalid_judgments_are_rejected_before_outputs_exist(tmp_path, fault):
    output, _, _, _, bindings, export = assignment(tmp_path)
    item = next(iter(bindings))
    export["decisions"] = [decision(item)]
    if fault == "unknown":
        export["decisions"][0]["item_id"] = "f" * 24
    elif fault == "duplicate":
        export["decisions"] *= 2
    elif fault == "other_workbench":
        export["workbench_sha256"] = "f" * 64
    elif fault == "unknown_issue":
        export["decisions"][0]["issue_id"] = "not-an-issue"
    else:
        export["method"] = "pending"
    path = tmp_path / "decisions.json"
    write_document(path, export)
    with pytest.raises(ValueError):
        import_workbench_judgments(output, path, tmp_path / "scored")
    assert not (tmp_path / "scored").exists()


def test_changed_capture_cannot_inherit_a_saved_assignment(tmp_path):
    output, _, _, _, _, export = assignment(tmp_path)
    capture = read_document(output / "capture-01.json")
    capture["capture"]["results"][0]["findings"][0]["summary"] = "A different claim"
    write_document(output / "capture-01.json", capture)
    path = tmp_path / "decisions.json"
    write_document(path, export)
    with pytest.raises(ValueError, match="digest mismatch"):
        import_workbench_judgments(output, path, tmp_path / "scored")


def test_assignment_binds_reviewer_metadata_without_disclosing_it(tmp_path):
    _, reports = captures(tmp_path)
    before, bindings = _document(reports, 7)
    changed = deepcopy(reports)
    changed[0]["capture"]["reviewer"]["model"] = "replacement-private-model"
    changed[0]["evidence_sha256"] = digest(changed[0]["capture"])
    after, rebound = _document(changed, 7)
    assert digest(before) != digest(after)
    assert {i for i, (s, _, _) in bindings.items() if s == 0}.isdisjoint(
        i for i, (s, _, _) in rebound.items() if s == 0
    )
    assert "replacement-private-model" not in json.dumps(after)


@pytest.mark.parametrize("rewrite_manifest", [False, True])
def test_valid_replacement_capture_cannot_inherit_old_judgments(tmp_path, rewrite_manifest):
    output, _, _, _, bindings, export = assignment(tmp_path)
    export["decisions"] = [decision(next(iter(bindings)))]
    capture = read_document(output / "capture-01.json")
    capture["capture"]["reviewer"]["model"] = "replacement-private-model"
    capture["evidence_sha256"] = digest(capture["capture"])
    write_document(output / "capture-01.json", capture)
    if rewrite_manifest:
        manifest = read_document(output / "workbench.json")
        reports = [read_document(output / f"capture-{i:02}.json") for i in (1, 2)]
        manifest["capture_evidence_sha256"] = [r["evidence_sha256"] for r in reports]
        document, _ = _document(reports, manifest["seed"])
        manifest["public_sha256"] = digest(document)
        write_document(output / "workbench.json", manifest)
    path = tmp_path / "old-decisions.json"
    write_document(path, export)
    with pytest.raises(ValueError):
        import_workbench_judgments(output, path, tmp_path / "scored")
    assert not (tmp_path / "scored").exists()


def test_existing_directories_are_preserved(tmp_path):
    paths, _ = captures(tmp_path)
    output = tmp_path / "existing"
    output.mkdir()
    marker = output / "owner-work.txt"
    marker.write_text("preserve this")
    with pytest.raises(FileExistsError):
        create_workbench(paths, output)
    assert marker.read_text() == "preserve this"


def test_duplicate_captures_and_different_datasets_are_refused(tmp_path):
    _, reports = captures(tmp_path)
    with pytest.raises(ValueError, match="duplicate"):
        _document([reports[0], reports[0]], 7)
    other = deepcopy(reports[1])
    other["capture"]["dataset_snapshot"]["examples"][0]["title"] = "Different population"
    other["capture"]["dataset"]["sha256"] = digest(other["capture"]["dataset_snapshot"])
    other["evidence_sha256"] = digest(other["capture"])
    with pytest.raises(ValueError, match="same frozen dataset"):
        _document([reports[0], other], 7)


def assessments(report):
    first = adjudication_template(report)
    first.update(assessor="assessor-one", method="calibration")
    for row in first["decisions"]:
        row.update(verdict="known_issue", issue_id="missing-tax")
    second = deepcopy(first)
    second["assessor"] = "assessor-two"
    return first, second


def test_agreement_exposes_conflicts_without_merging_or_dropping_pending(tmp_path):
    _, reports = captures(tmp_path)
    report = reports[1]
    first, second = assessments(report)
    second["decisions"][0].update(verdict="false_positive", issue_id=None)
    second["decisions"].pop()
    result = judgment_agreement(report, first, second)
    assert result["finding_count"] == 2
    assert result["counts"] == {"conflict": 1, "pending": 1}
    assert not result["automatic_consensus_or_scoring"]
    assert not result["assessor_identity_authenticated"]


def test_agreement_refuses_self_comparison_and_wrong_capture(tmp_path):
    _, reports = captures(tmp_path)
    first, second = assessments(reports[0])
    with pytest.raises(ValueError, match="different declared assessors"):
        judgment_agreement(reports[0], first, first)
    second["evaluation_sha256"] = "f" * 64
    with pytest.raises(ValueError, match="different evaluation"):
        judgment_agreement(reports[0], first, second)


def test_cli_builds_workbench_without_model_access(tmp_path):
    paths, _ = captures(tmp_path)
    result = CliRunner().invoke(
        app, ["review-adjudicate", *map(str, paths), "--output-dir", str(tmp_path / "ui")]
    )
    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["planned_review_count"] == 6
    assert (tmp_path / "ui/public/index.html").is_file()


def test_browser_state_regressions_run_without_frontend_dependencies():
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node is needed for the browser-state regression checks")
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [node, "--test", str(root / "tests/review_workbench.test.cjs")],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
