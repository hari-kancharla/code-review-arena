"""Read-only access to one explicitly configured real-PR comparison pilot."""

from fastapi import APIRouter, HTTPException, Response

from arena.core.config import review_pilot_path
from arena.review_eval.pilot import load_review_pilot

router = APIRouter(prefix="/review-pilot", tags=["review-pilot"])


@router.get("")
def review_pilot(response: Response) -> dict:
    response.headers["Cache-Control"] = "no-store"
    directory = review_pilot_path()
    if directory is None:
        raise HTTPException(status_code=404, detail="No PR review pilot is configured")
    try:
        return load_review_pilot(directory)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        # Do not expose local paths or a malformed capture's contents over HTTP.
        raise HTTPException(
            status_code=409,
            detail="The pilot is incomplete or its evidence failed validation",
        ) from exc
