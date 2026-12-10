from __future__ import annotations

import hashlib
import json
import platform
from importlib.metadata import PackageNotFoundError, version
from typing import Any

from arena.core.config import PROMPT_VERSION
from arena.core.models import RunResult

EXPERIMENT_PROTOCOL_VERSION = "arena.experiment/2"
_DEPENDENCY_DISTRIBUTIONS = (
    "cryptography",
    "fastapi",
    "httpx",
    "pydantic",
    "pytest",
    "PyYAML",
    "rich",
    "typer",
)


def _runtime_identity() -> dict[str, Any]:
    dependencies: dict[str, str | None] = {}
    for distribution in _DEPENDENCY_DISTRIBUTIONS:
        try:
            dependencies[distribution] = version(distribution)
        except PackageNotFoundError:
            dependencies[distribution] = None
    return {
        "python": platform.python_version(),
        "implementation": platform.python_implementation(),
        "platform": platform.platform(),
        "direct_dependencies": dependencies,
    }


def run_protocol(run: RunResult) -> dict[str, Any]:
    return {
        "protocol_version": EXPERIMENT_PROTOCOL_VERSION,
        "policy_version": 3,
        "run_schema_version": run.schema_version,
        "benchmark_set": run.benchmark_set,
        "prompt_version": run.metadata.prompt_version or PROMPT_VERSION,
        "benchmark_version": run.metadata.benchmark_version,
        "pack_id": run.metadata.pack_id,
        "evaluation_scope": run.metadata.evaluation_scope,
        "selected_case_id": run.metadata.selected_case_id,
        "pack_checksum": run.metadata.pack_checksum,
        "snapshot_manifest_digest": run.metadata.snapshot_manifest_digest,
        "snapshot_integrity_verified": run.metadata.snapshot_integrity_verified,
        "pack_release_statement_sha256": run.metadata.pack_release_statement_sha256,
        "pack_release_key_id": run.metadata.pack_release_key_id,
        "pack_release_envelope_sha256": run.metadata.pack_release_envelope_sha256,
        "pack_release_proof_required": run.metadata.pack_release_proof_required,
        "pack_release_proof_verified": run.metadata.pack_release_proof_verified,
        "harness_git_commit": run.metadata.git_commit,
        "harness_git_dirty": run.metadata.git_dirty,
        "harness_source_sha256": run.metadata.harness_source_sha256,
        "mode": run.mode,
        "beta": run.beta,
        "coverage_denominator": run.metadata.evaluation_scope,
        "execution_backend": run.execution_backend,
        "static_analysis_backend": run.static_analysis_backend,
        "pre_review_execution_backend": run.metadata.pre_review_execution_backend,
        "pre_review_static_analysis_backend": run.metadata.pre_review_static_analysis_backend,
        "pre_review_evidence_revealed": run.metadata.pre_review_evidence_revealed,
        "execution_images": sorted(
            [
                [case.case_id, case.execution_image_ref, case.execution_image_id]
                for case in run.case_results
            ]
        ),
        "pre_review_execution_images": sorted(
            [
                [
                    case.case_id,
                    case.pre_review_execution_image_ref,
                    case.pre_review_execution_image_id,
                ]
                for case in run.case_results
            ]
        ),
        "reviewer_oracle_reachable": run.metadata.reviewer_oracle_reachable,
        "metadata_assisted": run.metadata.metadata_assisted,
        "test_assisted": run.metadata.test_assisted,
        "reviewer_retrieval": run.metadata.reviewer_retrieval,
        "resource_policy": {
            "docker_memory": run.metadata.docker_memory,
            "docker_cpus": run.metadata.docker_cpus,
            "docker_pids": run.metadata.docker_pids,
            "docker_tmpfs_size": run.metadata.docker_tmpfs_size,
            "docker_runtime": run.metadata.docker_runtime or "default",
            "network": "none",
        },
        "environment": _runtime_identity(),
    }


def digest_document(document: dict[str, Any]) -> str:
    canonical = json.dumps(
        document,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def protocol_digest(run: RunResult) -> str:
    return digest_document(run_protocol(run))


def protocol_reasons(run: RunResult, expected: str) -> list[str]:
    reasons: list[str] = []
    if run.measurement_protocol is None or run.measurement_protocol_digest is None:
        reasons.append("measurement_protocol_missing")
    elif run.measurement_protocol_digest != digest_document(run.measurement_protocol):
        reasons.append("measurement_protocol_digest_invalid")
    actual = protocol_digest(run)
    if actual != expected:
        reasons.append("protocol_digest_mismatch")
    if run.run_status != "complete":
        reasons.append("run_not_complete")
    if run.coverage_rate != 1.0:
        reasons.append("incomplete_coverage")
    if run.metadata.snapshot_integrity_verified is not True:
        reasons.append("snapshot_integrity_unverified")
    if run.metadata.pack_digest_externally_verified is not True:
        reasons.append("pack_digest_not_externally_verified")
    if run.metadata.pack_digest_externally_verified is True and (
        not run.metadata.pack_release_statement_sha256
        or not run.metadata.pack_release_key_id
        or (
            run.metadata.pack_release_proof_required
            and (
                not run.metadata.pack_release_envelope
                or not run.metadata.pack_release_proof_verified
            )
        )
    ):
        reasons.append("pack_release_proof_missing")
    if run.metadata.git_dirty is not False:
        reasons.append("dirty_or_unknown_harness")
    if run.metadata.harness_source_sha256 is None:
        reasons.append("harness_source_digest_missing")
    case_ids = [case.case_id for case in run.case_results]
    if len(case_ids) != len(set(case_ids)):
        reasons.append("duplicate_case_ids")
    if run.completed_case_count != len(case_ids) or run.eligible_case_count != len(case_ids):
        reasons.append("case_count_mismatch")
    if run.deterministic_metrics is None:
        reasons.append("deterministic_metrics_missing")
    elif run.deterministic_metrics.beta != run.beta:
        reasons.append("metric_beta_mismatch")
    else:
        validation_count = sum(
            bool(
                case.deterministic_case_score and case.deterministic_case_score.validation_eligible
            )
            for case in run.case_results
        )
        if run.deterministic_metrics.validated_eligible_case_count != validation_count:
            reasons.append("validation_denominator_mismatch")
    return sorted(set(reasons))
