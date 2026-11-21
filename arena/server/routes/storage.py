from fastapi import APIRouter

from arena.core.config import database_path, runs_path
from arena.storage.reconcile import reconcile_storage

router = APIRouter(prefix="/storage", tags=["storage"])


@router.get("/health")
def storage_health() -> dict[str, object]:
    return reconcile_storage(
        runs_path(),
        database_path(),
        max_runs=25,
        max_total_bytes=512 * 1024 * 1024,
    ).model_dump()
