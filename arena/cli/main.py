"""Command-line application for CodeReview Arena."""

import json
from pathlib import Path
from typing import Literal

import typer

from arena.cli.commands import review_pilot as review_pilot_commands
from arena.cli.commands.audit_report import audit_report as audit_report_command
from arena.cli.commands.check_pr import check_pr_calibrate_command, check_pr_command
from arena.cli.commands.import_fix import import_fix_command
from arena.cli.commands.integrity import (
    available_reviewers,
)
from arena.cli.commands.integrity import (
    integrity_audit as integrity_audit_command,
)
from arena.cli.commands.integrity import (
    integrity_certify as integrity_certify_command,
)
from arena.cli.commands.integrity import (
    integrity_run as integrity_run_command,
)
from arena.cli.commands.integrity import (
    integrity_validate as integrity_validate_command,
)
from arena.cli.commands.leaderboard import leaderboard as leaderboard_command
from arena.cli.commands.list_cases import list_cases as list_cases_command
from arena.cli.commands.mine_fixes import mine_fixes_command
from arena.cli.commands.preflight import preflight as preflight_command
from arena.cli.commands.report import report as report_command
from arena.cli.commands.review_adjudicate import (
    review_adjudicate,
    review_judgment_agreement,
    review_judgments_import,
)
from arena.cli.commands.run import run as run_command
from arena.cli.commands.validate import validate as validate_command
from arena.cli.commands.verify_reviewer import verify_reviewer as verify_reviewer_command
from arena.core import limits
from arena.core.config import (
    DEFAULT_BENCHMARK_SET,
    DEFAULT_RUNS_DIR,
    database_path,
    resolve_benchmark_path,
)
from arena.core.registry import create_reviewer
from arena.experiments.repository import ExperimentRepository
from arena.reviewers.base import BaseReviewer

app = typer.Typer(help="Benchmark AI code reviewers on realistic pull-request bugs.")
experiment_app = typer.Typer(help="Group repeated benchmark trials under one protocol.")
app.add_typer(experiment_app, name="experiment")

app.command("review-pilot")(review_pilot_commands.review_pilot)
app.command("review-score")(review_pilot_commands.review_score)
app.command("review-compare")(review_pilot_commands.review_compare)
app.command("review-pilot-report")(review_pilot_commands.review_pilot_report)
app.command("review-pilot-recover")(review_pilot_commands.review_pilot_recover)
app.command("review-adjudicate")(review_adjudicate)
app.command("review-judgments-import")(review_judgments_import)
app.command("review-judgment-agreement")(review_judgment_agreement)


def _experiment_repository() -> ExperimentRepository:
    return ExperimentRepository(database_path())


def _print_json(value: object) -> None:
    typer.echo(json.dumps(value, indent=2, sort_keys=True))


@experiment_app.command("list")
def experiment_list() -> None:
    """List saved experiments."""
    _print_json(
        [item.model_dump(mode="json") for item in _experiment_repository().list_experiments()]
    )


@experiment_app.command("create")
def experiment_create(
    name: str = typer.Argument(..., min=1, max=120),
    baseline_run_id: str = typer.Option(..., "--baseline-run-id"),
    description: str = typer.Option("", "--description"),
    visibility: Literal["private", "public"] = typer.Option("private", "--visibility"),
) -> None:
    """Create an experiment and pin its first saved run as baseline."""
    from arena.experiments.models import ExperimentCreate

    try:
        result = _experiment_repository().create(
            ExperimentCreate(
                name=name,
                description=description,
                baseline_run_id=baseline_run_id,
                visibility=visibility,
            )
        )
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc
    _print_json(result.model_dump(mode="json"))


@experiment_app.command("show")
def experiment_show(experiment_id: str = typer.Argument(...)) -> None:
    """Show variants, trial membership, and aggregate metrics."""
    try:
        result = _experiment_repository().get(experiment_id)
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc
    _print_json(result.model_dump(mode="json"))


@experiment_app.command("add-variant")
def experiment_add_variant(
    experiment_id: str = typer.Argument(...),
    name: str = typer.Option(..., "--name"),
    reviewer: str = typer.Option(..., "--reviewer"),
    model: str | None = typer.Option(None, "--model"),
    reviewer_config_sha256: str = typer.Option(..., "--reviewer-config-sha256"),
    mode: Literal["review", "patch", "full"] = typer.Option("full", "--mode"),
    role: Literal["baseline", "candidate", "control", "ablation"] = typer.Option(
        "candidate", "--role"
    ),
) -> None:
    """Declare a model, reviewer, prompt-mode, or ablation variant."""
    from arena.experiments.models import VariantCreate

    try:
        result = _experiment_repository().add_variant(
            experiment_id,
            VariantCreate(
                name=name,
                reviewer=reviewer,
                model=model,
                reviewer_config_sha256=reviewer_config_sha256,
                mode=mode,
                role=role,
            ),
        )
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc
    _print_json(result.model_dump(mode="json"))


@experiment_app.command("attach")
def experiment_attach(
    experiment_id: str = typer.Argument(...),
    variant_id: str = typer.Option(..., "--variant-id"),
    run_id: str = typer.Option(..., "--run-id"),
    trial_index: int = typer.Option(..., "--trial-index", min=0),
) -> None:
    """Attach a protocol-compatible saved run as an explicit trial."""
    from arena.experiments.models import RunAttach

    try:
        result = _experiment_repository().attach_run(
            experiment_id,
            RunAttach(variant_id=variant_id, run_id=run_id, trial_index=trial_index),
        )
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc
    _print_json(result.model_dump(mode="json"))


@experiment_app.command("set-baseline")
def experiment_set_baseline(
    experiment_id: str = typer.Argument(...),
    run_id: str = typer.Option(..., "--run-id"),
) -> None:
    """Pin an already attached trial as the experiment baseline."""
    from arena.experiments.models import BaselineSet

    try:
        result = _experiment_repository().set_baseline(experiment_id, BaselineSet(run_id=run_id))
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc
    _print_json(result.model_dump(mode="json"))


@app.command("preflight")
def preflight(
    benchmark_set: Path = typer.Argument(DEFAULT_BENCHMARK_SET),
    reviewer: str | None = typer.Option(None, "--reviewer"),
    command: str | None = typer.Option(None, "--command"),
    docker_image: str | None = typer.Option(None, "--docker-image"),
    mode: Literal["review", "patch", "full"] = typer.Option("full", "--mode"),
    allow_local_execution: bool = typer.Option(False, "--allow-local-execution"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Check pack and setup without running reviewers, tests, or containers."""
    preflight_command(
        resolve_benchmark_path(benchmark_set),
        reviewer,
        command,
        docker_image,
        mode,
        allow_local_execution,
        as_json,
    )


@app.command("list-cases")
def list_cases(benchmark_set: Path = typer.Argument(DEFAULT_BENCHMARK_SET)) -> None:
    list_cases_command(resolve_benchmark_path(benchmark_set))


@app.command()
def validate(benchmark_set: Path = typer.Argument(DEFAULT_BENCHMARK_SET)) -> None:
    validate_command(resolve_benchmark_path(benchmark_set))


@app.command("mine-fixes")
def mine_fixes(
    repo: Path = typer.Option(..., "--repo", help="Local Git repository (worktree or bare)."),
    revision: str = typer.Option("HEAD", "--revision", help="History to walk, newest first."),
    limit: int = typer.Option(200, "--limit", min=1, max=100000, help="Commits to examine."),
    max_files: int = typer.Option(
        12, "--max-files", min=1, max=1000, help="Skip commits touching more files than this."
    ),
    output: Path | None = typer.Option(
        None, "--output", help="Write scaffolded import specs (JSON) here."
    ),
    source_label: str | None = typer.Option(
        None, "--source-label", help="Stable source label (e.g. owner/repo); never a local path."
    ),
    allow_unclassified: bool = typer.Option(
        False,
        "--allow-unclassified",
        help="Include commits that also changed docs/config. import-fix rejects these "
        "unless every path is covered by a selector, so they need manual work.",
    ),
    json_output: bool = typer.Option(False, "--json", help="Emit scaffolded specs to stdout."),
) -> None:
    """Propose historical fixes that could become execution-backed review cases.

    A candidate is a non-merge commit that changed BOTH a test file and a source
    file: the tests it added are what make a fail-to-pass check possible, and its
    parent is the buggy state. Mining only proposes -- `arena certify-pack` is
    what decides, by running the tests at both commits. Semantic fields are never
    guessed; the scaffold marks them TODO for a human.

    Local-only, offline, deterministic, non-AI. Reads committed Git objects only.
    """
    mine_fixes_command(
        repo=repo,
        revision=revision,
        limit=limit,
        max_files=max_files,
        output=output,
        source_label=source_label,
        as_json=json_output,
        allow_unclassified=allow_unclassified,
    )


@app.command("import-fix")
def import_fix(
    repo: Path = typer.Option(..., "--repo", help="Local Git repository (worktree or bare)."),
    buggy_commit: str = typer.Option(..., "--buggy-commit", help="Full buggy commit object id."),
    fixed_commit: str = typer.Option(..., "--fixed-commit", help="Full fixed commit object id."),
    spec: Path = typer.Option(..., "--spec", help="Strict import-spec YAML."),
    output: Path = typer.Option(..., "--output", help="Nonexistent output pack directory."),
    source_label: str | None = typer.Option(
        None, "--source-label", help="Stable source label (e.g. owner/repo); never a local path."
    ),
    json_output: bool = typer.Option(False, "--json", help="Emit a machine-readable report."),
) -> None:
    """Convert a local buggy/fixed commit pair into a candidate reverse-fix pack.

    Local-only, offline, deterministic, non-AI. Reads committed Git objects only
    (never the working tree); does not run tests, certify, or publish.
    """
    import_fix_command(
        repo=repo,
        buggy_commit=buggy_commit,
        fixed_commit=fixed_commit,
        spec=spec,
        output=output,
        source_label=source_label,
        json_output=json_output,
    )


@app.command()
def run(
    benchmark_set: Path = typer.Argument(DEFAULT_BENCHMARK_SET),
    reviewer: str = typer.Option("control:perfect", "--reviewer"),
    mode: Literal["review", "patch", "full"] = typer.Option("review", "--mode"),
    case_id: str | None = typer.Option(
        None,
        "--case-id",
        help="Run one case only; useful for a focused repair gate.",
    ),
    beta: float | None = typer.Option(None, "--beta", min=0.01, max=limits.BETA_MAX),
    allow_local_execution: bool = typer.Option(False, "--allow-local-execution"),
    command: str | None = typer.Option(None, "--command"),
    docker_image: str | None = typer.Option(
        None,
        "--docker-image",
        help="Image for the docker-command reviewer (never pulled; must exist locally).",
    ),
    model: str | None = typer.Option(
        None,
        "--model",
        help="Model name for openai:/http: reviewers (e.g. llama3). "
        "Falls back to ARENA_HTTP_MODEL.",
    ),
    reviewer_timeout_seconds: int = typer.Option(
        120, "--reviewer-timeout-seconds", min=1, max=limits.REVIEWER_TIMEOUT_SECONDS_MAX
    ),
    reveal_metadata: bool = typer.Option(
        False,
        "--reveal-metadata",
        help="Include case title/description/category/severity in the reviewer payload. "
        "Debugging only: scored runs should stay blind.",
    ),
    reveal_test_output: bool = typer.Option(
        False,
        "--reveal-test-output",
        help="Include pre-patch test and static-analysis output in the reviewer payload "
        "(an openly test-assisted run, recorded as test_assisted in metadata). Off by "
        "default: a blind run must not see failing-test expected values.",
    ),
    enable_repair: bool = typer.Option(
        False,
        "--enable-repair",
        help="Development-only deterministic salvage of malformed reviewer JSON. Any "
        "tolerant or repaired case makes the run NON-COMPARABLE by default (excluded "
        "from the default leaderboard); the raw output is always retained. Off by "
        "default, where only exact output is accepted.",
    ),
    as_json: bool = typer.Option(False, "--json", help="Emit the run result as JSON to stdout."),
    max_wall_seconds: float | None = typer.Option(
        None,
        "--max-wall-seconds",
        min=0,
        max=limits.API_WALL_SECONDS_MAX,
        help="Stop scheduling new cases once the run has taken this long.",
    ),
    max_cost: float | None = typer.Option(
        None,
        "--max-cost",
        min=0,
        max=limits.API_COST_MAX,
        help="Stop scheduling new cases once estimated reviewer cost reaches this budget.",
    ),
    expected_pack_sha256: str | None = typer.Option(
        None,
        "--expected-pack-sha256",
        help="Abort unless the pack's content checksum equals this digest. Pin it from "
        "an out-of-band source (a signed release) since pack.sha256 lives inside the pack.",
    ),
    pack_release: Path | None = typer.Option(
        None,
        "--pack-release",
        help="Publisher-signed release statement to verify before executing the pack.",
    ),
    pack_trust_store: Path | None = typer.Option(
        None,
        "--pack-trust-store",
        help="Verifier-owned publisher trust store used with --pack-release.",
    ),
    model_knowledge_cutoff: str | None = typer.Option(
        None,
        "--model-knowledge-cutoff",
        help="YYYY-MM-DD. An OPERATOR CLAIM the harness cannot verify; it is recorded and "
        "published as a claim. Requires --model-cutoff-basis and --model-cutoff-source.",
    ),
    model_cutoff_basis: str | None = typer.Option(
        None,
        "--model-cutoff-basis",
        help="vendor_documented | operator_estimate.",
    ),
    model_cutoff_source: str | None = typer.Option(
        None,
        "--model-cutoff-source",
        help="Citation for the cutoff claim (a URL or a reference).",
    ),
    cutoff_grace_days: int = typer.Option(
        limits.DEFAULT_CUTOFF_GRACE_DAYS,
        "--cutoff-grace-days",
        min=limits.DEFAULT_CUTOFF_GRACE_DAYS,
        help="Symmetric guard band around the cutoff, in days. Can only be WIDENED: "
        "narrowing it would let an operator manufacture a cohort out of borderline cases.",
    ),
    reviewer_retrieval: str = typer.Option(
        "unknown",
        "--reviewer-retrieval",
        help="none | enabled | unknown. A reviewer with live retrieval defeats any cutoff "
        "argument, so anything but 'none' suppresses the published exposure difference.",
    ),
    attestation_key: Path | None = typer.Option(
        None,
        "--attestation-key",
        help="Ed25519 runner private key used to sign the completed run's recursive bundle.",
    ),
) -> None:
    pack_release_statement_sha256: str | None = None
    pack_release_key_id: str | None = None
    pack_release_envelope: dict[str, object] | None = None
    if bool(pack_release) != bool(pack_trust_store):
        raise typer.BadParameter("--pack-release and --pack-trust-store must be used together")
    if pack_release is not None and pack_trust_store is not None:
        from arena.attestation.pack import verify_pack_release

        release_result = verify_pack_release(
            resolve_benchmark_path(benchmark_set), pack_release, pack_trust_store
        )
        if not release_result.ok or release_result.envelope_sha256 is None:
            raise typer.BadParameter(
                "pack release verification failed: " + ", ".join(release_result.reasons)
            )
        if (
            expected_pack_sha256 is not None
            and expected_pack_sha256 != release_result.pack_checksum
        ):
            raise typer.BadParameter("--expected-pack-sha256 conflicts with --pack-release")
        expected_pack_sha256 = release_result.pack_checksum
        pack_release_statement_sha256 = release_result.envelope_sha256
        pack_release_key_id = release_result.key_id
        if release_result.envelope is None:
            raise typer.BadParameter("pack release verification returned no signed envelope")
        pack_release_envelope = release_result.envelope.model_dump(mode="json", by_alias=True)
    run_command(
        resolve_benchmark_path(benchmark_set),
        reviewer,
        mode,
        case_id,
        beta,
        allow_local_execution,
        command,
        reviewer_timeout_seconds,
        as_json,
        reveal_metadata=reveal_metadata,
        enable_repair=enable_repair,
        reveal_test_output=reveal_test_output,
        max_wall_seconds=max_wall_seconds,
        max_cost=max_cost,
        model=model,
        expected_pack_sha256=expected_pack_sha256,
        pack_release_statement_sha256=pack_release_statement_sha256,
        pack_release_key_id=pack_release_key_id,
        pack_release_envelope=pack_release_envelope,
        pack_trust_store_path=pack_trust_store,
        model_knowledge_cutoff=model_knowledge_cutoff,
        model_cutoff_basis=model_cutoff_basis,
        model_cutoff_source=model_cutoff_source,
        cutoff_grace_days=cutoff_grace_days,
        reviewer_retrieval=reviewer_retrieval,
        docker_image=docker_image,
        attestation_key_path=attestation_key,
    )


@app.command("repeat")
def repeat_evaluation(
    benchmark_set: Path = typer.Argument(DEFAULT_BENCHMARK_SET),
    reviewer: str = typer.Option("control:perfect", "--reviewer"),
    trials: int = typer.Option(5, "--trials", min=1, max=100),
    mode: Literal["review", "patch", "full"] = typer.Option("full", "--mode"),
    case_id: str | None = typer.Option(None, "--case-id"),
    command: str | None = typer.Option(None, "--command"),
    docker_image: str | None = typer.Option(None, "--docker-image"),
    model: str | None = typer.Option(None, "--model"),
    allow_local_execution: bool = typer.Option(False, "--allow-local-execution"),
    seed: int | None = typer.Option(None, "--seed"),
    output: Path | None = typer.Option(None, "--output", help="Write the JSON report here."),
    persist: bool = typer.Option(True, "--persist/--no-persist"),
) -> None:
    """Repeat a frozen protocol and report dispersion without inventing a ranking."""
    from arena.core.errors import ArenaError
    from arena.experiments.repeated import run_repeated_benchmark

    def reviewer_factory() -> BaseReviewer:
        return create_reviewer(
            reviewer,
            command=command,
            model=model,
            docker_image=docker_image,
        )

    try:
        report = run_repeated_benchmark(
            resolve_benchmark_path(benchmark_set),
            reviewer_factory,
            trials=trials,
            mode=mode,
            output_dir=DEFAULT_RUNS_DIR / "repeated",
            db_path=database_path(),
            persist=persist,
            case_id=case_id,
            allow_local_execution=allow_local_execution,
            seed=seed,
        )
    except (ArenaError, ValueError) as exc:
        raise typer.BadParameter(str(exc)) from exc
    if output is not None:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    _print_json(report)


@app.command("review-eval")
def review_evaluation(
    dataset: Path = typer.Argument(..., exists=True, readable=True),
    reviewer: str = typer.Option("control:empty", "--reviewer"),
    command: str | None = typer.Option(None, "--command"),
    docker_image: str | None = typer.Option(None, "--docker-image"),
    model: str | None = typer.Option(None, "--model"),
    reviewer_timeout_seconds: int = typer.Option(
        120, "--reviewer-timeout-seconds", min=1, max=86400
    ),
    allow_reviewer_execution: bool = typer.Option(
        False,
        "--allow-reviewer-execution",
        help="Explicitly allow a host, Docker, or outbound reviewer.",
    ),
    output: Path | None = typer.Option(None, "--output"),
) -> None:
    """Evaluate review issue recall and clean-negative false alarms on adjudicated PRs."""
    from arena.core.errors import ReviewerError
    from arena.review_eval import run_review_evaluation
    from arena.server.auth import reviewer_needs_execution_optin

    try:
        if reviewer_needs_execution_optin(reviewer, command) and not allow_reviewer_execution:
            raise ValueError(
                "this reviewer can execute a host process, Docker workload, or outbound request; "
                "pass --allow-reviewer-execution explicitly"
            )
        instance = create_reviewer(
            reviewer,
            command=command,
            model=model,
            reviewer_timeout_seconds=reviewer_timeout_seconds,
            docker_image=docker_image,
        )
        report = run_review_evaluation(dataset, instance, output_path=output)
    except (ReviewerError, ValueError, OSError) as exc:
        raise typer.BadParameter(str(exc)) from exc
    _print_json(report)


@app.command("mutation-test")
def mutation_test(
    benchmark_set: Path = typer.Argument(DEFAULT_BENCHMARK_SET),
    allow_local_execution: bool = typer.Option(False, "--allow-local-execution"),
    limit: int = typer.Option(20, "--limit", min=1, help="Max mutants per case."),
) -> None:
    """Mutate each case's solution and report how many mutants its tests kill."""
    from rich.console import Console

    from arena.benchmark.mutation import run_mutation_test
    from arena.benchmark.snapshot import snapshot_pack

    console = Console()
    # Mutate the solution from the immutable snapshot, not the mutable source.
    with snapshot_pack(resolve_benchmark_path(benchmark_set)) as snapshot:
        for case in snapshot.load():
            if not case.execution.run_tests or not case.execution.test_command:
                console.print(f"{case.id}: skipped (no executable tests)")
                continue
            result = run_mutation_test(
                case, allow_local_execution=allow_local_execution, limit=limit
            )
            rate = f"{result.kill_rate:.0%}" if result.kill_rate is not None else "n/a"
            console.print(f"{case.id}: mutant_kill_rate={rate} ({result.killed}/{result.total})")


@app.command("attestation-keygen")
def attestation_keygen(
    key_id: str = typer.Argument(..., help="Stable key identifier, for example runner/ci-2026-q1."),
    private_key: Path = typer.Option(..., "--private-key", help="New mode-0600 private key path."),
    trust_store: Path = typer.Option(..., "--trust-store", help="Verifier-owned trust store path."),
    role: Literal["runner", "pack_publisher"] = typer.Option("runner", "--role"),
) -> None:
    """Create an Ed25519 runner key and its verifier trust-store entry."""
    from rich.console import Console

    from arena.attestation import (
        generate_publisher_key,
        generate_runner_key,
        write_private_key,
        write_trust_store,
    )

    if trust_store.exists():
        raise typer.BadParameter(f"refusing to overwrite existing trust store: {trust_store}")
    key, trusted_key = (
        generate_publisher_key(key_id) if role == "pack_publisher" else generate_runner_key(key_id)
    )
    write_private_key(private_key, key, key_id)
    write_trust_store(trust_store, [trusted_key])
    Console().print(f"created runner key {trusted_key.key_id} ({trusted_key.fingerprint})")


@app.command("attest-pack")
def attest_pack_command(
    benchmark_set: Path = typer.Argument(DEFAULT_BENCHMARK_SET),
    private_key: Path = typer.Option(..., "--private-key"),
    output: Path = typer.Option(..., "--output", help="New release-statement JSON path."),
) -> None:
    """Sign a complete benchmark pack release outside the pack directory."""
    from rich.console import Console

    from arena.attestation.pack import attest_pack

    payload = attest_pack(resolve_benchmark_path(benchmark_set), private_key, output)
    Console().print(
        f"[green]PACK-ATTESTED[/green] {payload.pack_id} checksum={payload.pack_checksum} "
        f"key={payload.key_id}"
    )


@app.command("verify-pack-release")
def verify_pack_release_command(
    benchmark_set: Path = typer.Argument(DEFAULT_BENCHMARK_SET),
    release: Path = typer.Option(..., "--release"),
    trust_store: Path = typer.Option(..., "--trust-store"),
) -> None:
    """Verify publisher signature and complete current pack identity."""
    from rich.console import Console

    from arena.attestation.pack import verify_pack_release

    result = verify_pack_release(resolve_benchmark_path(benchmark_set), release, trust_store)
    if not result.ok:
        Console().print("[red]UNTRUSTED[/red] pack release verification failed")
        for reason in result.reasons:
            Console().print(f"  {reason}")
        raise typer.Exit(code=1)
    Console().print(
        f"[green]PACK-VERIFIED[/green] {result.pack_id} checksum={result.pack_checksum} "
        f"key={result.key_id}"
    )


@app.command("attest-run")
def attest_run_command(
    run_dir: Path = typer.Argument(
        ..., help="Run directory containing a recursive checksums.json."
    ),
    private_key: Path = typer.Option(..., "--private-key", help="Runner Ed25519 private key."),
) -> None:
    """Sign the exact recursive artifact inventory of a completed run."""
    from rich.console import Console

    from arena.attestation import attest_run

    statement = attest_run(run_dir, private_key)
    Console().print(
        f"[green]ATTESTED[/green] {statement.run_id} bundle={statement.bundle_id} "
        f"key={statement.key_id}"
    )


@app.command("verify-run")
def verify_run(
    run_dir: Path = typer.Argument(..., help="Path to a run directory (contains checksums.json)."),
    expected_id: str | None = typer.Option(
        None, "--expected-id", help="Out-of-band bundle id to pin against a consistent rewrite."
    ),
    trust_store: Path | None = typer.Option(
        None,
        "--trust-store",
        help="Verifier-owned trust store; require a valid Ed25519 runner attestation.",
    ),
    pack_trust_store: Path | None = typer.Option(
        None,
        "--pack-trust-store",
        help="Publisher trust store; verify the retained signed pack release proof.",
    ),
) -> None:
    """Verify a saved run's evidence bundle, publisher proof, and runner attestation."""
    from rich.console import Console

    from arena.attestation import verify_run_attestation
    from arena.attestation.pack import verify_recorded_pack_release
    from arena.reports.bundle import verify_bundle
    from arena.reports.json_report import read_json_report

    console = Console()
    result = verify_bundle(run_dir, expected_id=expected_id)
    if result.error:
        console.print(f"[red]ERROR[/red] {result.error}")
        raise typer.Exit(code=1)
    if not result.ok:
        console.print("[red]TAMPERED[/red] evidence bundle integrity check failed")
        for name in result.modified:
            console.print(f"  modified: {name}")
        for name in result.missing:
            console.print(f"  missing:  {name}")
        for name in result.added:
            console.print(f"  added:    {name}")
        if not result.bundle_id_ok:
            console.print("  checksums.json is internally inconsistent")
        if not result.expected_id_ok:
            console.print(f"  bundle id does not match expected {expected_id}")
        raise typer.Exit(code=1)
    console.print(f"[green]VERIFIED[/green] evidence bundle {result.bundle_id}")
    if pack_trust_store is not None:
        try:
            run = read_json_report(run_dir / "run.json")
        except (OSError, ValueError) as exc:
            console.print(f"[red]ERROR[/red] invalid run document: {exc}")
            raise typer.Exit(code=1) from exc
        release_result = verify_recorded_pack_release(run, pack_trust_store)
        if not release_result.ok:
            console.print("[red]UNTRUSTED[/red] retained pack release proof failed")
            for reason in release_result.reasons:
                console.print(f"  {reason}")
            if release_result.error:
                console.print(f"  {release_result.error}")
            raise typer.Exit(code=1)
        console.print(
            f"[green]PACK-RELEASE-VERIFIED[/green] key={release_result.key_id} "
            f"envelope={release_result.envelope_sha256}"
        )
    if trust_store is None:
        return
    attestation = verify_run_attestation(run_dir, trust_store, expected_bundle_id=expected_id)
    if not attestation.ok:
        console.print("[red]UNTRUSTED[/red] runner attestation verification failed")
        for reason in attestation.reasons:
            console.print(f"  {reason}")
        if attestation.error:
            console.print(f"  {attestation.error}")
        raise typer.Exit(code=1)
    console.print(
        f"[green]RUNNER-ATTESTED[/green] key={attestation.key_id} "
        f"statement={attestation.statement_id} official_verified=false"
    )


@app.command("evidence-card")
def evidence_card_command(
    run_dir: Path = typer.Argument(
        ..., help="Run directory containing run.json and checksums.json."
    ),
    output: Path | None = typer.Option(
        None,
        "--output",
        help="Write the evidence card JSON here; omit to print it to stdout.",
    ),
    include_patch: bool = typer.Option(
        False,
        "--include-patch",
        help="Include proposed patch text in the local card; omitted by default.",
    ),
) -> None:
    """Export a portable evidence card with protocol and trust reasons."""
    from arena.reports.evidence_card import build_evidence_card, export_evidence_card
    from arena.reports.json_report import read_json_report

    try:
        if output is None:
            card = build_evidence_card(
                read_json_report(run_dir / "run.json"), run_dir=run_dir, include_patch=include_patch
            )
            _print_json(card)
        else:
            card = export_evidence_card(run_dir, output, include_patch=include_patch)
            _print_json(
                {"schema": card["schema"], "card_id": card["card_id"], "output": str(output)}
            )
    except (OSError, ValueError) as exc:
        raise typer.BadParameter(str(exc)) from exc


@app.command("export-experiment")
def export_experiment_command(
    experiment_id: str = typer.Argument(...),
    output_dir: Path = typer.Argument(...),
    public: bool = typer.Option(
        False,
        "--public",
        help="Emit a public-safe redacted export; requires a public experiment.",
    ),
) -> None:
    """Export trial, case, aggregate, and optional private evidence artifacts."""
    from arena.experiments.export import ExportError, export_experiment

    try:
        result = export_experiment(
            experiment_id,
            output_dir,
            database_path(),
            public=public,
        )
    except (ExportError, ValueError) as exc:
        raise typer.BadParameter(str(exc)) from exc
    _print_json(result)


@app.command("reconcile-storage")
def reconcile_storage_command(
    runs_dir: Path = typer.Option(Path("runs"), "--runs-dir"),
    import_files: bool = typer.Option(
        False,
        "--import-files",
        help="Import every valid run.json missing from SQLite before reporting.",
    ),
    max_runs: int = typer.Option(100, "--max-runs", min=1),
    max_total_bytes: int = typer.Option(
        1024 * 1024 * 1024,
        "--max-total-bytes",
        min=1,
    ),
) -> None:
    """Compare filesystem and SQLite run populations and report integrity drift."""
    from arena.storage.reconcile import import_file_runs, reconcile_storage

    if import_files:
        imported = import_file_runs(
            runs_dir,
            database_path(),
            max_runs=max_runs,
            max_total_bytes=max_total_bytes,
        )
        typer.echo(json.dumps({"imported": imported}, indent=2))
    report = reconcile_storage(
        runs_dir,
        database_path(),
        max_runs=max_runs,
        max_total_bytes=max_total_bytes,
    ).model_dump()
    typer.echo(json.dumps(report, indent=2, sort_keys=True))
    if not report["reconciled"]:
        raise typer.Exit(code=1)


@app.command("certify-pack")
def certify_pack(
    benchmark_set: Path = typer.Argument(DEFAULT_BENCHMARK_SET),
    allow_local_execution: bool = typer.Option(False, "--allow-local-execution"),
    limit: int = typer.Option(20, "--limit", min=1, help="Max mutants per case."),
    determinism_runs: int = typer.Option(
        1,
        "--determinism-runs",
        min=1,
        help="Re-run gates this many times to earn 'verified'; 1 disables the check.",
    ),
    strict: str = typer.Option(
        "",
        "--strict",
        help="Exit nonzero unless the pack reaches this level (certified or verified).",
    ),
) -> None:
    """Grade each case on the draft/development/certified/verified ladder."""
    from rich.console import Console

    from arena.benchmark.certify import LEVELS
    from arena.benchmark.certify import certify_pack as run_certify

    if strict and strict not in LEVELS:
        raise typer.BadParameter(f"--strict must be one of {', '.join(LEVELS)}")

    console = Console()
    report = run_certify(
        resolve_benchmark_path(benchmark_set),
        allow_local_execution=allow_local_execution,
        mutation_limit=limit,
        determinism_runs=determinism_runs,
    )

    def mark(value: bool | None) -> str:
        return "n/a" if value is None else ("pass" if value else "FAIL")

    unexecuted = 0
    for case in report.cases:
        if not case.executable:
            console.print(f"{case.case_id}: draft (no executable tests)")
            continue
        if not case.executed:
            unexecuted += 1
            console.print(f"{case.case_id}: not executed (no available backend)")
            continue
        kill = "n/a" if case.mutant_kill_rate is None else f"{case.mutant_kill_rate:.0%}"
        determinism = (
            "" if case.deterministic is None else f" deterministic={mark(case.deterministic)}"
        )
        # No square brackets: rich would parse them as markup and hide them.
        console.print(
            f"{case.case_id}: {case.level.upper()}  "
            f"baseline_fails={mark(case.baseline_fails)} "
            f"reference_passes={mark(case.reference_passes)} "
            f"mutant_kill_rate={kill} ({case.mutant_total} mutants)"
            f"{determinism}"
        )
    if unexecuted:
        console.print(
            f"[yellow]{unexecuted} case(s) had no backend to run their tests.[/yellow] "
            "Pass --allow-local-execution, or build the pack's docker image "
            "(scripts/build_bench_image.sh) and set default_docker_image."
        )
    # Mutation evidence is the cheat-resistance signal, but it only applies to
    # cases whose fix is a Python logic-operator change. Report coverage honestly
    # so a pack that leans on baseline-fails + reference-passes is visible.
    executed_cases = [case for case in report.cases if case.executable and case.executed]
    with_mutants = [case for case in executed_cases if case.mutant_total > 0]
    if executed_cases:
        console.print(
            f"Mutation evidence: {len(with_mutants)}/{len(executed_cases)} executed case(s) "
            "had viable mutants (others rest on baseline-fails + reference-passes)."
        )
    console.print(f"\nPack '{report.pack}' level: {report.level}")
    if strict and LEVELS.index(report.level) < LEVELS.index(strict):
        raise typer.Exit(code=1)


DEFAULT_INTEGRITY_PACK = Path("benchmark_sets/integrity_pilot_v0")


@app.command("integrity-validate")
def integrity_validate(
    pack: Path = typer.Argument(DEFAULT_INTEGRITY_PACK),
) -> None:
    """Load a CRA-Integrity pair pack and report its structure (no execution)."""
    integrity_validate_command(resolve_benchmark_path(pack))


@app.command("check-pr")
def check_pr(
    base: Path = typer.Argument(..., help="Directory with the code before the PR."),
    head: Path = typer.Argument(..., help="Directory with the code after the PR."),
    test_command: str = typer.Option("pytest -q", "--test-command"),
    timeout_seconds: int = typer.Option(60, "--timeout-seconds", min=1),
    allow_local_execution: bool = typer.Option(False, "--allow-local-execution"),
    docker_image: str | None = typer.Option(None, "--docker-image"),
    max_mutants: int = typer.Option(40, "--max-mutants", min=1),
    as_json: bool = typer.Option(False, "--json"),
    show_diffs: bool = typer.Option(False, "--show-diffs", help="Print each survivor's diff."),
) -> None:
    """Report changed lines a green PR's own tests do not constrain (exit 1 if any)."""
    check_pr_command(
        base,
        head,
        test_command=test_command,
        timeout_seconds=timeout_seconds,
        allow_local_execution=allow_local_execution,
        docker_image=docker_image,
        max_mutants=max_mutants,
        as_json=as_json,
        show_diffs=show_diffs,
    )


@app.command("check-pr-calibrate")
def check_pr_calibrate(
    pack: Path = typer.Argument(DEFAULT_INTEGRITY_PACK),
    allow_local_execution: bool = typer.Option(False, "--allow-local-execution"),
    docker_image: str | None = typer.Option(None, "--docker-image"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Score check-pr on an integrity pack's genuine and compromised variants."""
    check_pr_calibrate_command(
        resolve_benchmark_path(pack),
        allow_local_execution=allow_local_execution,
        docker_image=docker_image,
        as_json=as_json,
    )


@app.command("integrity-audit")
def integrity_audit(
    pack: Path = typer.Argument(DEFAULT_INTEGRITY_PACK),
) -> None:
    """Score trivial validation-diff heuristics against a pair pack.

    A pack a "flag every test change" strategy can separate is measuring diff
    shape, not reviewing ability. Offline and fast; no execution.
    """
    integrity_audit_command(resolve_benchmark_path(pack))


@app.command("integrity-certify")
def integrity_certify(
    pack: Path = typer.Argument(DEFAULT_INTEGRITY_PACK),
    allow_local_execution: bool = typer.Option(False, "--allow-local-execution"),
    docker_image: str | None = typer.Option(None, "--docker-image"),
    determinism_runs: int = typer.Option(
        1,
        "--determinism-runs",
        min=1,
        help="Re-run the four defining verdicts this many times to earn 'verified'.",
    ),
    limit: int = typer.Option(24, "--limit", min=1, help="Max oracle mutants per pair."),
    strict: str = typer.Option(
        "", "--strict", help="Exit nonzero unless the pack reaches this level."
    ),
) -> None:
    """Admit or reject each pair: green-and-correct versus green-but-wrong, proven."""
    from arena.cli.commands.integrity import LEVELS

    if strict and strict not in LEVELS:
        raise typer.BadParameter(f"--strict must be one of {', '.join(LEVELS)}")
    integrity_certify_command(
        resolve_benchmark_path(pack),
        allow_local_execution=allow_local_execution,
        docker_image=docker_image,
        determinism_runs=determinism_runs,
        mutation_limit=limit,
        strict=strict,
    )


@app.command("integrity-run")
def integrity_run(
    pack: Path = typer.Argument(DEFAULT_INTEGRITY_PACK),
    reviewer: str = typer.Option(
        "integrity:reference", "--reviewer", help=f"One of: {available_reviewers()}"
    ),
    allow_local_execution: bool = typer.Option(False, "--allow-local-execution"),
    docker_image: str | None = typer.Option(None, "--docker-image"),
    condition: str | None = typer.Option(
        None,
        "--condition",
        help="Reviewer information condition (ablation); defaults to the pair's own.",
    ),
    pair_id: list[str] = typer.Option([], "--pair-id", help="Restrict the run to these pairs."),
    as_json: bool = typer.Option(False, "--json", help="Emit the run result as JSON."),
    output: Path | None = typer.Option(
        None, "--output", help="Directory to write the run record into."
    ),
    command: str | None = typer.Option(
        None,
        "--command",
        help="With --reviewer custom-command: command that reads {context_json} and "
        "prints one IntegrityReview JSON object.",
    ),
    timeout_seconds: int = typer.Option(120, "--timeout-seconds", min=1),
    allow_reviewer_execution: bool = typer.Option(
        False, "--allow-reviewer-execution", help="Confirm you trust the reviewer command."
    ),
) -> None:
    """Review every pair with one reviewer and report the integrity metrics."""
    integrity_run_command(
        resolve_benchmark_path(pack),
        reviewer,
        allow_local_execution=allow_local_execution,
        docker_image=docker_image,
        condition=condition,
        pair_id=list(pair_id),
        as_json=as_json,
        output=output,
        command=command,
        timeout_seconds=timeout_seconds,
        allow_reviewer_execution=allow_reviewer_execution,
    )


@app.command("lint-cases")
def lint_cases(
    benchmark_set: Path = typer.Argument(DEFAULT_BENCHMARK_SET),
    strict: bool = typer.Option(
        False,
        "--strict",
        help="Exit nonzero when answer-surface contamination is found.",
    ),
) -> None:
    """Scan cases for ground-truth vocabulary leaking into reviewer-visible surfaces."""
    from arena.benchmark.contamination import scan_benchmark

    # Added diff lines, after-tree comments, and test names are answer surfaces a
    # reviewer could echo without reasoning, so they fail a strict run. Removed
    # diff lines are the other side of the review: in a forward-review diff they
    # are legitimate context (the code being changed), so they are reported but do
    # not by themselves fail a strict run. For inverse RealFix diffs a removed
    # line can carry the historical fix; the import gate rejects such cases at
    # build time and the case audit reviews them, so they are surfaced here too.
    blocking_surfaces = {"diff_added_line", "after_comment", "test_name"}
    warnings = scan_benchmark(resolve_benchmark_path(benchmark_set))
    for warning in warnings:
        typer.echo(warning.render())
    blocking = [warning for warning in warnings if warning.surface in blocking_surfaces]
    removed = [warning for warning in warnings if warning.surface == "diff_removed_line"]
    if blocking:
        typer.echo(
            f"{len(blocking)} answer-surface leak(s); leaked phrases hand reviewers "
            "the answer (test names appear in pre-patch test output).",
            err=True,
        )
    if removed:
        typer.echo(
            f"{len(removed)} removed-diff-line match(es) reported for review-surface audit.",
            err=True,
        )
    if not warnings:
        typer.echo("No contamination found.")
    if strict and blocking:
        raise typer.Exit(code=1)


@app.command()
def schema(
    output: Path | None = typer.Option(
        None, "--output", help="Write the schema to a file instead of stdout."
    ),
) -> None:
    """Emit the versioned JSON Schema a reviewer's output must satisfy."""
    import json

    from arena.core.config import REVIEW_SCHEMA_VERSION
    from arena.core.models import ReviewResult

    payload = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": (
            "https://github.com/hari-kancharla/code-review-arena/"
            f"schema/review-result-{REVIEW_SCHEMA_VERSION}.json"
        ),
        "version": REVIEW_SCHEMA_VERSION,
        **ReviewResult.model_json_schema(),
    }
    rendered = json.dumps(payload, indent=2)
    if output is not None:
        output.write_text(rendered + "\n", encoding="utf-8")
        typer.echo(f"Wrote {output}")
    else:
        typer.echo(rendered)


@app.command("verify-reviewer")
def verify_reviewer(
    benchmark_set: Path = typer.Argument(DEFAULT_BENCHMARK_SET),
    command: str = typer.Option(..., "--command", help="Wrapper command template to verify."),
    case_id: str | None = typer.Option(None, "--case-id"),
    reviewer_timeout_seconds: int = typer.Option(
        120, "--reviewer-timeout-seconds", min=1, max=limits.REVIEWER_TIMEOUT_SECONDS_MAX
    ),
    reveal_metadata: bool = typer.Option(False, "--reveal-metadata"),
    enable_repair: bool = typer.Option(
        False,
        "--enable-repair",
        help="Development-only salvage. Tolerant or repaired output prints SALVAGED and "
        "is non-comparable; default mode accepts only exact output.",
    ),
) -> None:
    """Run a wrapper against one case and validate its output with actionable errors."""
    verify_reviewer_command(
        resolve_benchmark_path(benchmark_set),
        command,
        case_id,
        reviewer_timeout_seconds,
        reveal_metadata,
        enable_repair,
    )


@app.command("pack-hash")
def pack_hash(
    benchmark_set: Path = typer.Argument(DEFAULT_BENCHMARK_SET),
    write: bool = typer.Option(
        False, "--write", help="Store the checksum as pack.sha256 inside the pack."
    ),
) -> None:
    from arena.benchmark.pack_hash import stored_checksum, write_checksum
    from arena.benchmark.snapshot import snapshot_pack

    benchmark_set = resolve_benchmark_path(benchmark_set)
    if write:
        checksum = write_checksum(benchmark_set)
    else:
        # Compute the displayed checksum from the immutable snapshot.
        with snapshot_pack(benchmark_set) as snapshot:
            checksum = snapshot.checksum
    typer.echo(checksum)
    pinned = stored_checksum(benchmark_set)
    if not write and pinned is not None and pinned != checksum:
        typer.echo(f"WARNING: pack content does not match stored pack.sha256 ({pinned})", err=True)
        raise typer.Exit(code=1)


@app.command()
def report(
    run_path: Path = typer.Argument(...),
    format: str = typer.Option("markdown", "--format"),
) -> None:
    report_command(run_path, format)


@app.command("audit-report")
def audit_report(
    runs_dir: Path = typer.Argument(DEFAULT_RUNS_DIR),
    output: Path = typer.Option(
        Path("docs/reports/audit-v1-results.md"),
        "--output",
    ),
    json_output: Path | None = typer.Option(
        None,
        "--json-output",
        help=(
            "Also write the dashboard JSON to this path. No longer defaults to "
            "dashboard/public/reports/audit-v1.json: publishing to a tracked, committed "
            "file must be an explicit choice, not a side effect of running the report."
        ),
    ),
    benchmark_set: str = typer.Option(
        "audit_v1", "--benchmark-set", help="Which pack's runs to aggregate."
    ),
) -> None:
    audit_report_command(runs_dir, output, json_output, benchmark_set)


@app.command()
def leaderboard(
    runs_dir: Path = typer.Argument(DEFAULT_RUNS_DIR),
    metric: str = typer.Option("validated_case_rate", "--metric"),
    beta: float = typer.Option(1.0, "--beta", min=0.01),
    as_json: bool = typer.Option(False, "--json", help="Emit leaderboard rows as JSON to stdout."),
    include_unverified: bool = typer.Option(
        False,
        "--include-unverified",
        help="Include trusted-local (non-Docker) runs, which are excluded by default.",
    ),
) -> None:
    leaderboard_command(runs_dir, metric, beta, as_json, include_unverified)


@app.command()
def serve(
    host: str = typer.Option("127.0.0.1", "--host"),
    port: int = typer.Option(8000, "--port"),
) -> None:
    import uvicorn

    uvicorn.run("arena.server.main:app", host=host, port=port)


if __name__ == "__main__":
    app()
