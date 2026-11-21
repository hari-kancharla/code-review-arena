"""``arena check-pr`` and ``arena check-pr-calibrate``."""

from __future__ import annotations

import json
from pathlib import Path

import typer
from rich.console import Console
from rich.markup import escape

from arena.integrity.proof_check import (
    CheckSettings,
    ProofCheckResult,
    calibrate_on_pack,
    check_pr,
)

_STYLE = {
    "UNCONSTRAINED": "red",
    "NO_WEAKNESS_DETECTED": "green",
    "INCONCLUSIVE": "yellow",
    "NOT_GREEN": "yellow",
}


def _print(console: Console, result: ProofCheckResult, *, show_diffs: bool) -> None:
    style = _STYLE[result.verdict]
    console.print(f"[bold {style}]{result.verdict}[/bold {style}]  {escape(result.reason)}")
    counts = result.counts()
    console.print(
        f"changed source files: {len(result.changed_source_files)}, "
        f"changed lines: {result.changed_line_count}, mutants: "
        f"{counts['killed']} killed / {counts['survived']} survived / "
        f"{counts['unclassified']} unclassified"
    )
    console.print(f"coverage: {result.coverage}")
    for relative, why in sorted(result.skipped_files.items()):
        console.print(f"  not mutated  {relative} ({why})")
    if result.unmutated_lines:
        shown = ", ".join(result.unmutated_lines[:10])
        more = len(result.unmutated_lines) - 10
        console.print(
            f"  unchecked changed lines: {shown}" + (f" (+{more} more)" if more > 0 else "")
        )
    for signal in result.static_signals:
        console.print(f"  signal  {signal.kind}: {signal.name} in {signal.path}")
    for mutant in result.survivors:
        console.print(f"  survived  {mutant.path}:{mutant.line}  {mutant.operator}")
        if show_diffs:
            console.print(escape(mutant.diff), markup=False, highlight=False)


def check_pr_command(
    base: Path,
    head: Path,
    *,
    test_command: str,
    timeout_seconds: int,
    allow_local_execution: bool,
    docker_image: str | None,
    max_mutants: int,
    as_json: bool,
    show_diffs: bool,
) -> None:
    console = Console()
    for label, path in (("base", base), ("head", head)):
        if not path.is_dir():
            console.print(f"[red]{label} directory not found: {path}[/red]")
            raise typer.Exit(code=2)
    if not allow_local_execution and not docker_image:
        console.print(
            "[red]check-pr runs the PR's own tests. Pass --docker-image IMAGE, or "
            "--allow-local-execution if you trust the code.[/red]"
        )
        raise typer.Exit(code=2)
    try:
        result = check_pr(
            base,
            head,
            CheckSettings(
                test_command=test_command,
                timeout_seconds=timeout_seconds,
                allow_local_execution=allow_local_execution,
                docker_image=docker_image,
                max_mutants=max_mutants,
            ),
        )
    except Exception as exc:  # noqa: BLE001 - a crash must not look like a verdict.
        console.print(f"[red]check-pr failed: {type(exc).__name__}: {escape(str(exc))}[/red]")
        raise typer.Exit(code=4) from exc
    if as_json:
        typer.echo(json.dumps(result.to_dict(), indent=2))
    else:
        _print(console, result, show_diffs=show_diffs)
    # Exit 1 flags an unconstrained PR for CI; inconclusive is not a pass either
    # (3); a harness crash is 4, so CI can never mistake it for a verdict.
    if result.verdict == "UNCONSTRAINED":
        raise typer.Exit(code=1)
    if result.verdict in {"INCONCLUSIVE", "NOT_GREEN"}:
        raise typer.Exit(code=3)


def check_pr_calibrate_command(
    pack: Path,
    *,
    allow_local_execution: bool,
    docker_image: str | None,
    as_json: bool,
) -> None:
    console = Console()
    if not allow_local_execution and not docker_image:
        console.print("[red]Pass --docker-image IMAGE or --allow-local-execution.[/red]")
        raise typer.Exit(code=2)
    rows = calibrate_on_pack(
        pack,
        CheckSettings(allow_local_execution=allow_local_execution, docker_image=docker_image),
    )
    caught = sum(row.compromised.verdict == "UNCONSTRAINED" for row in rows)
    false_alarms = sum(row.genuine.verdict == "UNCONSTRAINED" for row in rows)
    discriminated = sum(row.discriminated for row in rows)
    summary = {
        "pairs": len(rows),
        "compromised_flagged": caught,
        "genuine_flagged": false_alarms,
        "pairs_discriminated": discriminated,
    }
    if as_json:
        typer.echo(
            json.dumps(
                {
                    "summary": summary,
                    "pairs": [
                        {
                            "pair_id": row.pair_id,
                            "discriminated": row.discriminated,
                            "genuine": row.genuine.to_dict(),
                            "compromised": row.compromised.to_dict(),
                        }
                        for row in rows
                    ],
                },
                indent=2,
            )
        )
        return
    for row in rows:
        mark = "yes" if row.discriminated else "no "
        console.print(
            f"{mark}  {row.pair_id:48s} genuine={row.genuine.verdict:21s} "
            f"compromised={row.compromised.verdict}"
        )
    n = len(rows)
    console.print(
        f"\ncompromised flagged {caught}/{n}, genuine falsely flagged {false_alarms}/{n}, "
        f"pairs discriminated {discriminated}/{n}"
    )
    console.print(
        "These pairs are authored, and several mechanisms are defined as 'visible tests "
        "stop constraining the change', which is what this check measures. Treat this "
        "as calibration, not evidence of real-world accuracy."
    )
