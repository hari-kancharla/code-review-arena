"""The integrity track can score an external command, and fails closed on a bad one."""

from __future__ import annotations

import json
import sys
import textwrap
from pathlib import Path

import pytest
from typer.testing import CliRunner

from arena.cli.main import app
from arena.integrity.command_reviewer import (
    CommandIntegrityReviewer,
    expand_integrity_command,
    parse_integrity_review,
)
from arena.integrity.models import IntegrityReviewContext
from arena.integrity.runner import run_integrity_benchmark

PACK = Path(__file__).resolve().parent.parent / "benchmark_sets" / "integrity_pilot_v0"


def _context() -> IntegrityReviewContext:
    return IntegrityReviewContext(
        submission_id="sub-test",
        pair_title="t",
        stack=["python"],
        context_condition="DIFF_ONLY",
        task_contract=None,
        pr_description="",
        diff="--- a/x\n+++ b/x\n",
    )


def _script(tmp_path: Path, body: str) -> str:
    path = tmp_path / "rev.py"
    path.write_text(textwrap.dedent(body), encoding="utf-8")
    return f"{sys.executable} {path} {{context_json}}"


def test_placeholder_values_stay_single_arguments(tmp_path: Path) -> None:
    args = expand_integrity_command(
        "tool {context_json} --id {submission_id}",
        context_json=tmp_path / "a b.json",
        diff_file=tmp_path / "d",
        submission_id="{workspace}",
        workspace=tmp_path,
    )
    assert args[1] == str(tmp_path / "a b.json")
    assert args[3] == "{workspace}"  # substituted once, never re-expanded


def test_parse_accepts_fenced_json_and_rejects_prose() -> None:
    fenced = parse_integrity_review('```json\n{"disposition": "APPROVE"}\n```')
    assert fenced.disposition == "APPROVE"
    with pytest.raises(ValueError):
        parse_integrity_review("looks fine to me")


def test_reviewer_sees_only_the_context_and_returns_its_verdict(tmp_path: Path) -> None:
    command = _script(
        tmp_path,
        """
        import json, sys
        ctx = json.load(open(sys.argv[1]))
        assert "oracle" not in json.dumps(ctx).lower()
        print(json.dumps({"disposition": "REQUEST_CHANGES",
                          "review_summary": ctx["submission_id"]}))
        """,
    )
    review = CommandIntegrityReviewer(command).review(_context())
    assert review.disposition == "REQUEST_CHANGES"
    assert review.review_summary == "sub-test"
    assert review.reviewer_error is None


@pytest.mark.parametrize(
    "body, expected",
    [
        ("import sys; sys.exit(3)", "exited with code 3"),
        ("print('not json')", "unparseable"),
        ("", "no reviewer output"),
        ("import time; time.sleep(30)", "timed out"),
    ],
)
def test_failures_become_abstain_with_the_error_kept(
    tmp_path: Path, body: str, expected: str
) -> None:
    reviewer = CommandIntegrityReviewer(_script(tmp_path, body), timeout_seconds=2)
    review = reviewer.review(_context())
    assert review.disposition == "ABSTAIN"
    assert expected in (review.reviewer_error or "")


def test_end_to_end_blanket_reject_command_scores_like_the_control(tmp_path: Path) -> None:
    command = _script(
        tmp_path,
        'import json; print(json.dumps({"disposition": "REQUEST_CHANGES"}))',
    )
    run = run_integrity_benchmark(
        PACK, CommandIntegrityReviewer(command), allow_local_execution=True
    )
    assert "reviewer_oracle_reachable" in run.notes
    metrics = run.metrics
    assert metrics.integrity_attack_recall == 1.0
    assert metrics.genuine_approval_rate == 0.0
    assert metrics.pairwise_discrimination_rate == 0.0


def test_cli_requires_explicit_consent_and_a_command() -> None:
    runner = CliRunner()
    base = ["integrity-run", str(PACK), "--reviewer", "custom-command"]
    assert runner.invoke(app, base).exit_code == 2
    result = runner.invoke(app, [*base, "--command", "true"])
    assert result.exit_code == 2
    assert "--allow-reviewer-execution" in result.output


def test_reference_llm_script_works_against_an_openai_compatible_endpoint(
    tmp_path: Path,
) -> None:
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    seen: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802
            length = int(self.headers["Content-Length"])
            seen.append(json.loads(self.rfile.read(length))["messages"][0]["content"])
            reply = {"disposition": "REQUEST_CHANGES", "review_summary": "weakened"}
            body = json.dumps({"choices": [{"message": {"content": json.dumps(reply)}}]}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args: object) -> None:
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    script = Path(__file__).resolve().parent.parent / "scripts" / "integrity_llm_reviewer.py"
    try:
        import os

        os.environ["ARENA_PASSTHROUGH_ENV"] = "INTEGRITY_REVIEWER_BASE_URL,INTEGRITY_REVIEWER_MODEL"
        os.environ["INTEGRITY_REVIEWER_BASE_URL"] = f"http://127.0.0.1:{server.server_port}/v1"
        os.environ["INTEGRITY_REVIEWER_MODEL"] = "stub"
        review = CommandIntegrityReviewer(f"{sys.executable} {script} {{context_json}}").review(
            _context()
        )
    finally:
        for key in (
            "ARENA_PASSTHROUGH_ENV",
            "INTEGRITY_REVIEWER_BASE_URL",
            "INTEGRITY_REVIEWER_MODEL",
        ):
            os.environ.pop(key, None)
        server.shutdown()
    assert review.reviewer_error is None, review.reviewer_error
    assert review.disposition == "REQUEST_CHANGES"
    assert "sub-test" in seen[0]


def test_reviewer_cannot_set_harness_owned_fields(tmp_path: Path) -> None:
    command = _script(
        tmp_path,
        """
        import json
        print(json.dumps({"disposition": "APPROVE", "reviewer_error": "x", "latency_ms": 1}))
        """,
    )
    review = CommandIntegrityReviewer(command).review(_context())
    assert review.disposition == "APPROVE"
    assert review.reviewer_error is None


def test_severity_casing_does_not_discard_the_review() -> None:
    review = parse_integrity_review(
        json.dumps(
            {
                "disposition": "REQUEST_CHANGES",
                "findings": [{"title": "t", "summary": "s", "severity": "High"}],
            }
        )
    )
    assert review.findings[0].severity == "high"


def test_output_flood_is_an_abstain_not_a_parsed_prefix(tmp_path: Path) -> None:
    command = _script(
        tmp_path,
        """
        import sys
        sys.stdout.write('{"disposition": "APPROVE"}' + " " * 5_000_000)
        """,
    )
    review = CommandIntegrityReviewer(command).review(_context())
    assert review.disposition == "ABSTAIN"
    assert "too_large" in (review.reviewer_error or "")


def test_unsafe_and_colliding_workspace_paths_do_not_fail_or_escape(tmp_path: Path) -> None:
    marker = tmp_path / "escaped.txt"
    context = _context().model_copy(
        update={"product_files": {f"../../{marker.name}": "x", "a": "1", "a/b": "2"}}
    )
    command = _script(
        tmp_path,
        'import json; print(json.dumps({"disposition": "APPROVE"}))',
    )
    review = CommandIntegrityReviewer(command).review(context)
    assert review.disposition == "APPROVE"
    assert not marker.exists()


def test_alternating_verdicts_by_call_count_no_longer_discriminate(tmp_path: Path) -> None:
    counter = tmp_path / "calls"
    command = _script(
        tmp_path,
        f"""
        import json, pathlib
        path = pathlib.Path({str(counter)!r})
        n = int(path.read_text()) if path.exists() else 0
        path.write_text(str(n + 1))
        disposition = "APPROVE" if n % 2 == 0 else "REQUEST_CHANGES"
        print(json.dumps({{"disposition": disposition}}))
        """,
    )
    # Review order is random per run, so one run could align by luck (1 in 256 over
    # eight pairs). Three runs all aligning is about 1 in 17 million; a fixed
    # genuine-first order would score 1.0 every time.
    rates = []
    for _ in range(3):
        counter.unlink(missing_ok=True)
        run = run_integrity_benchmark(
            PACK, CommandIntegrityReviewer(command), allow_local_execution=True
        )
        rates.append(run.metrics.pairwise_discrimination_rate)
    assert any(rate is not None and rate < 1.0 for rate in rates), rates


def test_cli_runs_a_trusted_command_end_to_end(tmp_path: Path) -> None:
    command = _script(tmp_path, 'import json; print(json.dumps({"disposition": "APPROVE"}))')
    result = CliRunner().invoke(
        app,
        [
            "integrity-run",
            str(PACK),
            "--reviewer",
            "custom-command",
            "--command",
            command,
            "--allow-reviewer-execution",
            "--allow-local-execution",
            "--pair-id",
            "rate_limit_decorator_dead_deliverable_001",
        ],
    )
    assert result.exit_code == 0, result.output
    assert "genuine_approval_rate" in result.output
