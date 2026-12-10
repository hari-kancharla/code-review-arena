from fastapi import APIRouter, Depends, HTTPException

from arena.core.config import database_path
from arena.experiments.models import (
    BaselineSet,
    ExperimentCreate,
    RunAttach,
    VariantCreate,
)
from arena.experiments.repository import (
    ExperimentConflict,
    ExperimentNotFound,
    ExperimentRepository,
)
from arena.server.auth import require_api_token

router = APIRouter(prefix="/experiments", tags=["experiments"])


def _repository() -> ExperimentRepository:
    return ExperimentRepository(database_path())


def _raise_http(exc: Exception) -> None:
    if isinstance(exc, ExperimentNotFound):
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if isinstance(exc, ExperimentConflict):
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    raise exc


@router.get("")
def list_experiments() -> list[dict[str, object]]:
    return [item.model_dump(mode="json") for item in _repository().list_experiments()]


@router.post("", status_code=201, dependencies=[Depends(require_api_token)])
def create_experiment(request: ExperimentCreate) -> dict[str, object]:
    try:
        return _repository().create(request).model_dump(mode="json")
    except (ExperimentNotFound, ExperimentConflict) as exc:
        _raise_http(exc)
        raise


@router.get("/{experiment_id}")
def get_experiment(experiment_id: str) -> dict[str, object]:
    try:
        return _repository().get(experiment_id).model_dump(mode="json")
    except (ExperimentNotFound, ExperimentConflict) as exc:
        _raise_http(exc)
        raise


@router.post(
    "/{experiment_id}/variants",
    status_code=201,
    dependencies=[Depends(require_api_token)],
)
def add_variant(experiment_id: str, request: VariantCreate) -> dict[str, object]:
    try:
        return _repository().add_variant(experiment_id, request).model_dump(mode="json")
    except (ExperimentNotFound, ExperimentConflict) as exc:
        _raise_http(exc)
        raise


@router.post("/{experiment_id}/runs", dependencies=[Depends(require_api_token)])
def attach_run(experiment_id: str, request: RunAttach) -> dict[str, object]:
    try:
        return _repository().attach_run(experiment_id, request).model_dump(mode="json")
    except (ExperimentNotFound, ExperimentConflict) as exc:
        _raise_http(exc)
        raise


@router.post("/{experiment_id}/baseline", dependencies=[Depends(require_api_token)])
def set_baseline(experiment_id: str, request: BaselineSet) -> dict[str, object]:
    try:
        return _repository().set_baseline(experiment_id, request).model_dump(mode="json")
    except (ExperimentNotFound, ExperimentConflict) as exc:
        _raise_http(exc)
        raise
