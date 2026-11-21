from fastapi import APIRouter, HTTPException, Query

from arena.attestation.runtime import configured_attestation
from arena.core.config import database_path
from arena.core.errors import StorageError
from arena.reports.leaderboard import trust_decision_from_run
from arena.storage.repository import MAX_RUN_DOCUMENT_BYTES, RunRepository

router = APIRouter(tags=["leaderboard"])


@router.get("/leaderboard")
def leaderboard(
    include_unverified: bool = False,
    include_attestation: bool = False,
    limit: int = Query(default=200, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    attestation_limit: int = Query(default=10, ge=1, le=50),
) -> list[dict[str, object]]:
    repository = RunRepository(database_path())
    try:
        rows = repository.leaderboard(
            include_unverified=include_unverified,
            limit=limit,
            offset=offset,
            scan_limit=2000,
            max_scan_bytes=256 * 1024 * 1024,
        )
    except StorageError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    if not include_attestation:
        return rows
    for index, row in enumerate(rows):
        if index >= attestation_limit:
            row["attestation_omitted"] = True
            continue
        try:
            run = repository.get(str(row["run_id"]), max_bytes=MAX_RUN_DOCUMENT_BYTES)
        except StorageError:
            row["attestation_omitted"] = True
            continue
        if run is None:
            continue
        decision = trust_decision_from_run(run)
        attestation = configured_attestation(run)
        if attestation is not None:
            decision["attestation"] = attestation
            if attestation.get("ok") is True:
                decision["assurance"] = "runner_attested"
        row["comparability"] = decision
        if attestation is not None:
            row["attestation"] = attestation
    return rows
