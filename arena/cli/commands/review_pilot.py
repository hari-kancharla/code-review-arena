"""Local collection, adjudication and comparison commands for real PRs."""

from __future__ import annotations

import json
from pathlib import Path

import typer

from arena.cli.commands.preflight import check_reviewer
from arena.core.errors import ArenaError
from arena.core.registry import create_reviewer
from arena.review_eval.adjudication import (
    adjudication_template,
    load_scored_evaluation,
    score_review_evaluation,
)
from arena.review_eval.artifacts import read_document, write_document
from arena.review_eval.comparison import compare_review_evaluations, render_comparison
from arena.review_eval.pilot import plan_review_pilot, refresh_review_pilot, run_review_pilot
from arena.review_eval.recovery import recover_review_pilot
from arena.review_eval.replay import ReplayReviewer
from arena.reviewers.base import BaseReviewer
from arena.server.auth import reviewer_needs_execution_optin


def review_pilot(
    dataset: Path = typer.Argument(..., exists=True, readable=True),
    output_dir: Path | None = typer.Option(None, "--output-dir"),
    baseline: str = typer.Option(..., "--baseline"),
    candidate: str = typer.Option(..., "--candidate"),
    baseline_command: str | None = typer.Option(None, "--baseline-command"),
    candidate_command: str | None = typer.Option(None, "--candidate-command"),
    baseline_model: str | None = typer.Option(None, "--baseline-model"),
    candidate_model: str | None = typer.Option(None, "--candidate-model"),
    baseline_image: str | None = typer.Option(None, "--baseline-image"),
    candidate_image: str | None = typer.Option(None, "--candidate-image"),
    trials: int = typer.Option(1, "--trials", min=1, max=10),
    seed: int = typer.Option(7, "--seed"),
    reviewer_timeout_seconds: int = typer.Option(
        120, "--reviewer-timeout-seconds", min=1, max=86400
    ),
    allow_reviewer_execution: bool = typer.Option(False, "--allow-reviewer-execution"),
    plan_only: bool = typer.Option(
        False, "--plan-only", help="Preview the plan without calls or writes."
    ),
) -> None:
    """Compare two reviewer configurations on frozen PRs; save every response and attempt."""

    def factory(
        spec: str, command: str | None, model: str | None, image: str | None
    ) -> BaseReviewer:
        if spec.startswith("replay:"):
            return ReplayReviewer(Path(spec.removeprefix("replay:")))
        if reviewer_needs_execution_optin(spec, command) and not (
            allow_reviewer_execution or plan_only
        ):
            raise ValueError(
                "this reviewer can execute or contact a service; pass --allow-reviewer-execution"
            )
        return create_reviewer(
            spec,
            command=command,
            model=model,
            docker_image=image,
            reviewer_timeout_seconds=reviewer_timeout_seconds,
        )

    try:
        if plan_only:
            checks: list[dict[str, str]] = []
            for arm, spec, command, image in (
                ("baseline", baseline, baseline_command, baseline_image),
                ("candidate", candidate, candidate_command, candidate_image),
            ):
                if (command is not None and spec not in {"custom-command", "docker-command"}) or (
                    image is not None and spec != "docker-command"
                ):
                    checks.append(
                        {
                            "arm": arm,
                            "status": "fail",
                            "detail": "Command/image options do not match the selected reviewer.",
                        }
                    )
                if not spec.startswith("replay:"):
                    checks.extend(
                        {"arm": arm, "status": check.status, "detail": check.detail}
                        for check in check_reviewer(spec, command, image)
                    )
            if any(check["status"] == "fail" for check in checks):
                typer.echo(
                    json.dumps(
                        {"execution_performed": False, "setup_valid": False, "checks": checks},
                        indent=2,
                    )
                )
                raise typer.Exit(code=1)
            preview = plan_review_pilot(
                dataset,
                lambda: factory(baseline, baseline_command, baseline_model, baseline_image),
                lambda: factory(candidate, candidate_command, candidate_model, candidate_image),
                trials=trials,
                seed=seed,
            )
            preview.update(setup_valid=True, checks=checks)
            typer.echo(json.dumps(preview, indent=2))
            return
        if output_dir is None:
            raise ValueError("--output-dir is required to collect a pilot")
        report = run_review_pilot(
            dataset,
            lambda: factory(baseline, baseline_command, baseline_model, baseline_image),
            lambda: factory(candidate, candidate_command, candidate_model, candidate_image),
            output_dir,
            trials=trials,
            seed=seed,
        )
    except (ArenaError, ValueError, OSError, KeyError) as exc:
        raise typer.BadParameter(str(exc)) from exc
    typer.echo(
        json.dumps(
            {
                "status": report["status"],
                "unique_pr_count": report["unique_pr_count"],
                "trials": report["trial_count"],
                "planned_calls": report["planned_calls"],
                "report": str(output_dir / "index.html"),
            },
            indent=2,
        )
    )


def review_score(
    evaluation: Path = typer.Argument(..., exists=True, readable=True),
    judgments: Path | None = typer.Option(None, "--judgments", exists=True, readable=True),
    output: Path = typer.Option(..., "--output"),
    template: bool = typer.Option(False, "--template"),
) -> None:
    """Create a pending judgment template, or score bound judgments without rerunning reviews."""
    try:
        report = read_document(evaluation)
        if template:
            result = adjudication_template(report)
        else:
            if judgments is None:
                raise ValueError("supply --judgments, or use --template to prepare adjudication")
            result = score_review_evaluation(report, read_document(judgments))
        write_document(output, result)
    except (ValueError, OSError, KeyError, TypeError) as exc:
        raise typer.BadParameter(str(exc)) from exc
    typer.echo(str(output))


def review_compare(
    baseline: Path = typer.Argument(..., exists=True, readable=True),
    candidate: Path = typer.Argument(..., exists=True, readable=True),
    output: Path = typer.Option(..., "--output"),
    html: Path | None = typer.Option(None, "--html"),
) -> None:
    """Compare captured reviews; reject incompatible inputs and withhold incomplete score deltas."""
    try:
        result = compare_review_evaluations(
            load_scored_evaluation(baseline), load_scored_evaluation(candidate)
        )
        write_document(output, result)
        if html is not None:
            render_comparison(result, html)
    except (ValueError, OSError, KeyError, TypeError) as exc:
        raise typer.BadParameter(str(exc)) from exc
    typer.echo(json.dumps({"status": result["status"], "reasons": result["reasons"]}, indent=2))


def review_pilot_report(
    output_dir: Path = typer.Argument(..., exists=True, file_okay=False),
) -> None:
    """Refresh a frozen pilot after adjudication, requiring every planned trial."""
    try:
        result = refresh_review_pilot(output_dir)
    except (ValueError, OSError, KeyError, TypeError) as exc:
        raise typer.BadParameter(str(exc)) from exc
    typer.echo(
        json.dumps({"status": result["status"], "report": str(output_dir / "index.html")}, indent=2)
    )


def review_pilot_recover(
    source: Path = typer.Argument(..., exists=True, file_okay=False),
    output_dir: Path = typer.Option(..., "--output-dir"),
) -> None:
    """Export saved responses from an interrupted pilot; never retry reviewers."""
    try:
        report = recover_review_pilot(source, output_dir)
    except (ValueError, OSError, KeyError, TypeError) as exc:
        raise typer.BadParameter(str(exc)) from exc
    typer.echo(
        json.dumps(
            {
                "status": report["status"],
                "planned_calls": report["planned_calls"],
                "report": str(output_dir / "index.html"),
            }
        )
    )
