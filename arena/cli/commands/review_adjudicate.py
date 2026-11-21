"""Offline assessment workspaces and bound judgment import."""

import json
from pathlib import Path

import typer

from arena.core.errors import ArenaError
from arena.review_eval.artifacts import read_document, write_document
from arena.review_eval.workbench import (
    create_workbench,
    import_workbench_judgments,
    judgment_agreement,
)


def _print_json(value: object) -> None:
    typer.echo(json.dumps(value, indent=2, sort_keys=True))


def review_adjudicate(
    evaluations: list[Path] = typer.Argument(..., exists=True, readable=True),
    output_dir: Path = typer.Option(..., "--output-dir"),
    seed: int | None = typer.Option(None, "--seed", help="Private random assignment by default."),
) -> None:
    """Build a blind, offline browser workbench; never contact a model."""
    try:
        summary = create_workbench(evaluations, output_dir, seed=seed)
    except (ArenaError, ValueError, OSError, KeyError) as exc:
        raise typer.BadParameter(str(exc)) from exc
    _print_json({**summary, "workbench": str(output_dir / "public/index.html")})


def review_judgments_import(
    workbench: Path = typer.Argument(..., exists=True, file_okay=False),
    judgments: Path = typer.Argument(..., exists=True, readable=True),
    output_dir: Path = typer.Option(..., "--output-dir"),
) -> None:
    """Validate exported judgments and write newly scored copies of every capture."""
    try:
        summary = import_workbench_judgments(workbench, judgments, output_dir)
    except (ArenaError, ValueError, OSError, KeyError) as exc:
        raise typer.BadParameter(str(exc)) from exc
    _print_json(summary)


def review_judgment_agreement(
    evaluation: Path = typer.Argument(..., exists=True, readable=True),
    first: Path = typer.Argument(..., exists=True, readable=True),
    second: Path = typer.Argument(..., exists=True, readable=True),
    output: Path = typer.Option(..., "--output"),
) -> None:
    """Expose assessor disagreements and missing judgments; never merge them silently."""
    try:
        if output.exists():
            raise ValueError("agreement output must be a new file")
        report = judgment_agreement(
            read_document(evaluation), read_document(first), read_document(second)
        )
        write_document(output, report)
    except (ArenaError, ValueError, OSError, KeyError) as exc:
        raise typer.BadParameter(str(exc)) from exc
    _print_json({"finding_count": report["finding_count"], "counts": report["counts"]})
