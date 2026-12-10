"""FastAPI application entrypoint.

Intended for local or trusted-network use; do not expose publicly as-is.
Set ARENA_API_TOKEN to require a token on run creation. Host execution and
Docker-backed fixture execution have separate server opt-ins; both remain off
by default.
"""

from fastapi import Depends, FastAPI

from arena import __version__
from arena.core import limits
from arena.server.auth import require_read_token
from arena.server.middleware import BodySizeLimitMiddleware
from arena.server.routes import cases, experiments, leaderboard, review_pilot, runs, storage

app = FastAPI(title="CodeReview Arena API", version=__version__)
# Bound request-body bytes before Starlette buffers/parses them (pre-parse memory cap).
app.add_middleware(BodySizeLimitMiddleware, max_bytes=limits.API_REQUEST_BODY_BYTES)
read_dependencies = [Depends(require_read_token)]
app.include_router(cases.router, dependencies=read_dependencies)
app.include_router(runs.router, dependencies=read_dependencies)
app.include_router(experiments.router, dependencies=read_dependencies)
app.include_router(storage.router, dependencies=read_dependencies)
app.include_router(review_pilot.router, dependencies=read_dependencies)
app.include_router(leaderboard.router, dependencies=read_dependencies)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "version": __version__}
