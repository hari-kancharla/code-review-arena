from pathlib import PurePosixPath

from fastapi import APIRouter, Depends, HTTPException, Query

from arena.attestation.pack import verify_pack_release_snapshot_document
from arena.attestation.runtime import configured_attestation
from arena.benchmark.benchmark_runner import run_benchmark
from arena.benchmark.case_loader import build_context
from arena.benchmark.snapshot import snapshot_pack
from arena.core.config import (
    benchmark_root,
    database_path,
    pack_trust_store_path,
    resolve_benchmark_set,
    trusted_pack_hashes,
)
from arena.core.errors import ArenaError, ReviewerError, StorageError
from arena.core.models import RunResult
from arena.core.registry import create_reviewer
from arena.reports.comparison import compare_runs
from arena.reports.leaderboard import trust_decision_from_run
from arena.server.auth import (
    require_api_token,
    reviewer_needs_execution_optin,
    server_docker_execution_enabled,
    server_local_execution_enabled,
)
from arena.server.jobs import job_queue
from arena.server.schemas import CreateRunRequest
from arena.storage.repository import MAX_RUN_DOCUMENT_BYTES, RunRepository

router = APIRouter(prefix="/runs", tags=["runs"])


def _trust_decision(run: RunResult, *, include_attestation: bool = True) -> dict[str, object]:
    decision = trust_decision_from_run(run)
    if not include_attestation:
        return decision
    attestation = configured_attestation(run)
    if attestation is not None:
        decision["attestation"] = attestation
        if attestation["ok"] is True:
            decision["assurance"] = "runner_attested"
    return decision


@router.get("")
def runs(
    include_attestation: bool = False,
    limit: int = Query(default=200, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    attestation_limit: int = Query(default=10, ge=1, le=50),
) -> list[dict[str, object]]:
    repository = RunRepository(database_path())
    summaries = repository.list_runs(limit=limit, offset=offset)
    for index, summary in enumerate(summaries):
        try:
            run = repository.get(str(summary["id"]), max_bytes=MAX_RUN_DOCUMENT_BYTES)
        except StorageError:
            summary["comparability"] = None
            if include_attestation:
                summary["attestation_omitted"] = True
            continue
        if run is None:
            continue
        decision = _trust_decision(
            run, include_attestation=include_attestation and index < attestation_limit
        )
        summary["comparability"] = decision
        if include_attestation and index < attestation_limit:
            summary["attestation"] = decision.get("attestation")
        elif include_attestation:
            summary["attestation_omitted"] = True
    return summaries


@router.get("/compare")
def compare(
    baseline: str = Query(min_length=1, max_length=256),
    candidate: str = Query(min_length=1, max_length=256),
) -> dict[str, object]:
    if baseline == candidate:
        raise HTTPException(status_code=400, detail="Baseline and candidate must differ")
    repository = RunRepository(database_path())
    try:
        baseline_run = repository.get(baseline, max_bytes=MAX_RUN_DOCUMENT_BYTES)
        candidate_run = repository.get(candidate, max_bytes=MAX_RUN_DOCUMENT_BYTES)
    except StorageError as exc:
        raise HTTPException(status_code=413, detail=str(exc)) from exc
    if baseline_run is None:
        raise HTTPException(status_code=404, detail="Baseline run not found")
    if candidate_run is None:
        raise HTTPException(status_code=404, detail="Candidate run not found")
    result = compare_runs(baseline_run, candidate_run)
    for side, run in (("baseline", baseline_run), ("candidate", candidate_run)):
        attestation = configured_attestation(run)
        side_summary = result.get(side)
        trust = side_summary.get("trust") if isinstance(side_summary, dict) else None
        if attestation is not None and isinstance(trust, dict):
            trust["attestation"] = attestation
            if attestation["ok"] is True:
                trust["assurance"] = "runner_attested"
    return result


def _normalize_benchmark_set(value: str) -> str:
    """Accept the legacy "benchmark_sets/<name>" form by reducing it to <name>."""
    parts = PurePosixPath(value.replace("\\", "/")).parts
    if len(parts) == 2 and parts[0] == benchmark_root().name:
        return parts[1]
    return value


@router.post("", status_code=202, dependencies=[Depends(require_api_token)])
def create_run(request: CreateRunRequest) -> dict[str, object]:
    benchmark_dir = resolve_benchmark_set(_normalize_benchmark_set(request.benchmark_set))
    if benchmark_dir is None:
        raise HTTPException(status_code=400, detail="Unknown benchmark set")
    expected_pack_sha256 = request.expected_pack_sha256
    pack_release_envelope = request.pack_release_envelope
    pack_trust_store = pack_trust_store_path()
    pack_release_statement_sha256: str | None = None
    pack_release_key_id: str | None = None
    admitted_pack_checksum: str | None = None
    admitted_pack_manifest_digest: str | None = None
    try:
        with snapshot_pack(benchmark_dir) as snapshot:
            admitted_pack_checksum = snapshot.checksum
            admitted_pack_manifest_digest = snapshot.manifest_digest
            cases = snapshot.load_and_validate()
            if request.case_id is not None and request.case_id not in {case.id for case in cases}:
                raise HTTPException(status_code=400, detail="Unknown case id for benchmark set")
            evaluation_cases = (
                [case for case in cases if case.id == request.case_id]
                if request.case_id is not None
                else cases
            )
            pack_requires_docker = any(
                case.execution.run_tests
                and case.execution.test_command
                and case.execution.docker_image is not None
                for case in evaluation_cases
            )
            pack_requires_local = any(
                (
                    case.execution.run_tests
                    and case.execution.test_command
                    and case.execution.docker_image is None
                )
                or (case.execution.run_static_analysis and case.execution.static_analysis_command)
                for case in evaluation_cases
            )
            if pack_release_envelope is not None:
                if pack_trust_store is None:
                    raise HTTPException(
                        status_code=403,
                        detail=(
                            "Pack release verification is disabled; configure "
                            "ARENA_PACK_TRUST_STORE."
                        ),
                    )
                release_result = verify_pack_release_snapshot_document(
                    snapshot,
                    pack_release_envelope,
                    pack_trust_store,
                )
                if not release_result.ok or release_result.pack_checksum is None:
                    raise HTTPException(
                        status_code=400,
                        detail="Pack release verification failed: "
                        + ", ".join(release_result.reasons),
                    )
                if (
                    request.expected_pack_sha256 is not None
                    and request.expected_pack_sha256 != release_result.pack_checksum
                ):
                    raise HTTPException(
                        status_code=400, detail="Pack release conflicts with expected digest"
                    )
                expected_pack_sha256 = release_result.pack_checksum
                pack_release_statement_sha256 = release_result.envelope_sha256
                pack_release_key_id = release_result.key_id
    except HTTPException:
        raise
    except (ArenaError, OSError) as exc:
        raise HTTPException(status_code=400, detail=f"Invalid benchmark pack: {exc}") from exc
    if (
        request.allow_local_execution
        and pack_requires_local
        and not server_local_execution_enabled()
    ):
        raise HTTPException(
            status_code=403,
            detail="Local execution over HTTP is disabled; set "
            "ARENA_SERVER_ALLOW_LOCAL_EXECUTION=1 on the server to opt in.",
        )
    docker_execution_requested = pack_requires_docker and (
        request.mode != "review" or request.allow_local_execution
    )
    if docker_execution_requested and not server_docker_execution_enabled():
        raise HTTPException(
            status_code=403,
            detail="Docker-backed evaluation over HTTP is disabled; set "
            "ARENA_SERVER_ALLOW_DOCKER_EXECUTION=1 on the server to opt in.",
        )
    if expected_pack_sha256 is not None and pack_release_envelope is None:
        trusted_hashes = trusted_pack_hashes()
        if expected_pack_sha256 not in trusted_hashes:
            raise HTTPException(
                status_code=400,
                detail=(
                    "expected_pack_sha256 must match a server-side digest in "
                    "ARENA_TRUSTED_PACK_HASHES; caller-supplied trust claims are not accepted"
                ),
            )
    # Resolve the spec first so an unknown or malformed reviewer still reports a
    # helpful 400 rather than being masked by the 403 below. Constructing a
    # reviewer is inert -- every implementation only stores its configuration, and
    # nothing is spawned or fetched until the job runs.
    try:
        reviewer = create_reviewer(
            request.reviewer,
            command=request.command,
            model=request.model,
            docker_image=request.docker_image,
        )
    except ReviewerError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    # Then gate the reviewer spec itself, not just the pack-execution flag. A
    # custom-command reviewer spawns a caller-supplied process, and an
    # openai:/http: reviewer makes the server fetch a caller-supplied URL; both
    # are things an unauthenticated POST must not be able to do while
    # allow_local_execution is still false.
    if request.reviewer == "docker-command" and not server_docker_execution_enabled():
        raise HTTPException(
            status_code=403,
            detail="Docker-backed reviewer execution over HTTP is disabled; set "
            "ARENA_SERVER_ALLOW_DOCKER_EXECUTION=1 on the server to opt in.",
        )
    if (
        request.reviewer != "docker-command"
        and reviewer_needs_execution_optin(request.reviewer, request.command)
        and not server_local_execution_enabled()
    ):
        raise HTTPException(
            status_code=403,
            detail="This reviewer runs a local command or calls an external URL, which is "
            "disabled over HTTP; set ARENA_SERVER_ALLOW_LOCAL_EXECUTION=1 on the server "
            "to opt in.",
        )

    def execute() -> str:
        return run_benchmark(
            benchmark_dir,
            reviewer,
            mode=request.mode,
            case_id=request.case_id,
            beta=request.beta,
            allow_local_execution=request.allow_local_execution,
            max_wall_seconds=request.max_wall_seconds,
            max_cost=request.max_cost,
            expected_pack_sha256=expected_pack_sha256,
            admitted_pack_checksum=admitted_pack_checksum,
            admitted_pack_manifest_digest=admitted_pack_manifest_digest,
            pack_release_statement_sha256=pack_release_statement_sha256,
            pack_release_key_id=pack_release_key_id,
            pack_release_envelope=pack_release_envelope,
            pack_trust_store_path=pack_trust_store,
        ).run_id

    job = job_queue().submit(execute)
    if job is None:
        raise HTTPException(status_code=429, detail="Run queue is full; retry later")
    return {"job_id": job.id, "status": job.status, "status_url": f"/runs/jobs/{job.id}"}


@router.get("/jobs/{job_id}")
def job_status(job_id: str) -> dict[str, object]:
    job = job_queue().get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return job.model_dump(mode="json")


@router.get("/{run_id}")
def run_detail(run_id: str) -> dict[str, object]:
    try:
        run = RunRepository(database_path()).get(run_id, max_bytes=MAX_RUN_DOCUMENT_BYTES)
    except StorageError as exc:
        raise HTTPException(status_code=413, detail=str(exc)) from exc
    if run is None:
        raise HTTPException(status_code=404, detail="Run not found")
    return {
        **run.model_dump(mode="json"),
        "comparability": _trust_decision(run),
    }


@router.get("/{run_id}/cases/{case_id}")
def run_case_detail(run_id: str, case_id: str) -> dict[str, object]:
    try:
        run = RunRepository(database_path()).get(run_id, max_bytes=MAX_RUN_DOCUMENT_BYTES)
    except StorageError as exc:
        raise HTTPException(status_code=413, detail=str(exc)) from exc
    if run is None:
        raise HTTPException(status_code=404, detail="Run not found")
    for result in run.case_results:
        if result.case_id == case_id:
            benchmark_dir = resolve_benchmark_set(run.benchmark_set)
            if benchmark_dir is None:
                return {
                    **result.model_dump(mode="json"),
                    "pack_drifted": True,
                    "recorded_pack_checksum": run.metadata.pack_checksum,
                    "current_pack_checksum": None,
                    "recorded_snapshot_manifest_digest": run.metadata.snapshot_manifest_digest,
                    "current_snapshot_manifest_digest": None,
                }
            # Diff/ground-truth context comes from the immutable snapshot -- but
            # of the pack as it is NOW, while the score beside it was measured
            # against the pack as it was THEN. Editing a pack in place therefore
            # used to render a stored score next to a completely different bug,
            # presented as that run's evidence. Serve the context only when the
            # pack still hashes to what the run recorded.
            recorded = run.metadata.pack_checksum
            recorded_manifest = run.metadata.snapshot_manifest_digest
            with snapshot_pack(benchmark_dir) as snapshot:
                if (
                    not recorded
                    or not recorded_manifest
                    or snapshot.checksum != recorded
                    or snapshot.manifest_digest != recorded_manifest
                ):
                    return {
                        **result.model_dump(mode="json"),
                        "pack_drifted": True,
                        "recorded_pack_checksum": recorded,
                        "current_pack_checksum": snapshot.checksum,
                        "recorded_snapshot_manifest_digest": recorded_manifest,
                        "current_snapshot_manifest_digest": snapshot.manifest_digest,
                    }
                for case in snapshot.load():
                    if case.id == case_id:
                        context = build_context(case)
                        return {
                            **result.model_dump(mode="json"),
                            "pack_drifted": False,
                            "diff": context.diff,
                            "ground_truth": case.ground_truth.model_dump(mode="json"),
                            "stack": case.stack,
                        }
            return {
                **result.model_dump(mode="json"),
                "pack_drifted": True,
                "recorded_pack_checksum": recorded,
                "current_pack_checksum": snapshot.checksum,
                "recorded_snapshot_manifest_digest": recorded_manifest,
                "current_snapshot_manifest_digest": snapshot.manifest_digest,
            }
    raise HTTPException(status_code=404, detail="Case result not found")
