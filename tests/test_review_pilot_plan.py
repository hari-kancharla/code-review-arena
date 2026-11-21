"""Plan a real-PR comparison without calls, writes or premature score claims."""

import json

import pytest
from typer.testing import CliRunner

from arena.cli.main import app
from arena.review_eval.pilot import plan_review_pilot, run_review_pilot
from tests.test_review_pilot import Reviewer, dataset_file


def test_preview_matches_the_executed_frozen_plan_without_collecting(tmp_path):
    dataset = dataset_file(tmp_path)
    reviewers = []

    def factory():
        reviewer = Reviewer()
        reviewers.append(reviewer)
        return reviewer

    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    preview = plan_review_pilot(dataset, factory, factory, trials=2, seed=13)
    assert all(not reviewer.contexts for reviewer in reviewers)
    assert {p.name: p.read_bytes() for p in tmp_path.iterdir()} == before
    assert preview["plan"]["planned_calls"] == 12
    assert preview["unique_pr_count"] == 3
    assert not preview["execution_performed"] and not preview["connectivity_checked"]
    assert "issue_precision" not in preview
    actual = run_review_pilot(dataset, Reviewer, Reviewer, tmp_path / "run", trials=2, seed=13)
    assert actual["plan_sha256"] == preview["plan_sha256"]


def test_cli_http_plan_needs_no_execution_optin_and_never_leaks_credentials(tmp_path, monkeypatch):
    dataset = dataset_file(tmp_path)
    secret = "private-test-token"
    monkeypatch.setenv("ARENA_HTTP_API_KEY", secret)

    def forbidden(*args, **kwargs):
        raise AssertionError("Offline preview must not execute a reviewer")

    monkeypatch.setattr("arena.reviewers.http.HttpReviewer.review", forbidden)
    monkeypatch.setattr("arena.cli.commands.review_pilot.run_review_pilot", forbidden)
    output = tmp_path / "never-created"
    response = CliRunner().invoke(
        app,
        [
            "review-pilot",
            str(dataset),
            "--baseline",
            f"openai:http://user:{secret}@127.0.0.1:7000/v1",
            "--candidate",
            "http:http://127.0.0.1:7001/review",
            "--baseline-model",
            "first",
            "--candidate-model",
            "second",
            "--trials",
            "3",
            "--plan-only",
            "--output-dir",
            str(output),
        ],
    )
    assert response.exit_code == 0, response.output
    assert secret not in response.output and "http://" not in response.output
    preview = json.loads(response.output)
    assert preview["plan"]["planned_calls"] == 18
    assert preview["reviewers"][0]["api_key_configured"] is True
    assert [r["model"] for r in preview["reviewers"]] == ["first", "second"]
    assert not output.exists()


def test_plan_rejects_missing_command_without_execution_or_writes(tmp_path):
    output = tmp_path / "never-created"
    result = CliRunner().invoke(
        app,
        [
            "review-pilot",
            str(dataset_file(tmp_path)),
            "--baseline",
            "custom-command",
            "--baseline-command",
            "/missing/reviewer",
            "--candidate",
            "control:perfect",
            "--plan-only",
            "--output-dir",
            str(output),
        ],
    )
    assert result.exit_code == 1
    assert json.loads(result.output)["setup_valid"] is False
    assert not output.exists()


def test_collection_still_requires_output_and_execution_optin(tmp_path):
    args = [
        "review-pilot",
        str(dataset_file(tmp_path)),
        "--baseline",
        "http:http://127.0.0.1:7000",
        "--candidate",
        "http:http://127.0.0.1:7001",
    ]
    assert CliRunner().invoke(app, args).exit_code != 0
    assert CliRunner().invoke(app, args + ["--output-dir", str(tmp_path / "run")]).exit_code != 0
    assert not (tmp_path / "run").exists()


@pytest.mark.parametrize(
    "options", [{"trials": True}, {"trials": 0}, {"trials": 11}, {"seed": False}, {"seed": 1.5}]
)
def test_preview_rejects_invalid_plan_types(tmp_path, options):
    with pytest.raises(ValueError):
        plan_review_pilot(dataset_file(tmp_path), Reviewer, Reviewer, **options)


@pytest.mark.parametrize("option", ["--baseline-command", "--baseline-image"])
def test_preview_rejects_ignored_adapter_options(tmp_path, option):
    result = CliRunner().invoke(
        app,
        [
            "review-pilot",
            str(dataset_file(tmp_path)),
            "--baseline",
            "http:http://127.0.0.1:7000",
            "--candidate",
            "control:perfect",
            "--plan-only",
            option,
            "ignored",
        ],
    )
    assert result.exit_code == 1
    assert json.loads(result.output)["setup_valid"] is False
