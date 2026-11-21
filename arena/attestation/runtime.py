from __future__ import annotations

from arena.attestation.service import verify_run_attestation
from arena.core.config import attestation_trust_store_path, runs_path
from arena.core.models import RunResult


def configured_attestation(run: RunResult) -> dict[str, object] | None:
    trust_store = attestation_trust_store_path()
    if trust_store is None:
        return None
    verification = verify_run_attestation(
        runs_path() / run.run_id,
        trust_store,
        expected_run=run,
    )
    return verification.model_dump()
