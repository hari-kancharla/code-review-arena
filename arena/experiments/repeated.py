from __future__ import annotations

import hashlib
import json
import random
import statistics
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

from arena.benchmark.benchmark_runner import run_benchmark
from arena.core.models import RunResult
from arena.experiments.protocol import digest_document, run_protocol
from arena.reports.leaderboard import eligibility_reasons_from_run
from arena.reviewers.base import BaseReviewer

MIN_DESCRIPTIVE_TRIALS = 5


def _metric_stats(values: list[float]) -> dict[str, float | int | None]:
    if not values:
        return {"count": 0, "mean": None, "stddev": None, "min": None, "max": None}
    return {
        "count": len(values),
        "mean": round(statistics.mean(values), 6),
        "stddev": round(statistics.stdev(values), 6) if len(values) > 1 else 0.0,
        "min": round(min(values), 6),
        "max": round(max(values), 6),
    }


def _run_document_digest(run: RunResult) -> str:
    encoded = json.dumps(
        run.model_dump(mode="json"),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _file_digest(path: Path) -> str | None:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def _protocol_reasons(results: list[RunResult]) -> list[str]:
    reasons: set[str] = set()
    digests: list[str] = []
    documents: list[str] = []
    identities: set[tuple[object, ...]] = set()
    for result in results:
        if result.run_status != "complete":
            reasons.add("run_not_complete")
        if result.coverage_rate != 1.0:
            reasons.add("incomplete_coverage")
        if not result.metadata.pack_checksum:
            reasons.add("pack_identity_missing")
        if not result.metadata.snapshot_manifest_digest:
            reasons.add("snapshot_identity_missing")
        if not result.metadata.reviewer_config_sha256:
            reasons.add("reviewer_config_identity_missing")
        identities.add(
            (
                result.benchmark_set,
                result.metadata.pack_checksum,
                result.metadata.snapshot_manifest_digest,
                result.metadata.evaluation_scope,
                result.metadata.selected_case_id,
                result.reviewer,
                result.model,
                result.metadata.reviewer_config_sha256,
                result.mode,
            )
        )
        protocol = result.measurement_protocol
        digest = result.measurement_protocol_digest
        if protocol is None or digest is None:
            reasons.add("measurement_protocol_missing")
            continue
        try:
            actual = digest_document(protocol)
            document = json.dumps(protocol, sort_keys=True, separators=(",", ":"), allow_nan=False)
        except (TypeError, ValueError):
            reasons.add("measurement_protocol_invalid")
            continue
        if actual != digest:
            reasons.add("measurement_protocol_digest_invalid")
        try:
            if actual != digest_document(run_protocol(result)):
                reasons.add("measurement_protocol_not_canonical")
        except (TypeError, ValueError):
            reasons.add("measurement_protocol_not_canonical")
        digests.append(digest)
        documents.append(document)
    if len(set(digests)) > 1:
        reasons.add("protocol_digest_mismatch")
    if len(set(documents)) > 1:
        reasons.add("protocol_document_mismatch")
    if len(identities) > 1:
        reasons.add("protocol_scope_mismatch")
    return sorted(reasons)


def _run_record(result: RunResult, trial_index: int, output_dir: Path) -> dict[str, Any]:
    run_path = output_dir / result.run_id / "run.json"
    manifest_path = output_dir / result.run_id / "run_manifest.json"
    return {
        "trial_index": trial_index,
        "run_id": result.run_id,
        "run_path": str(run_path),
        "run_document_sha256": _run_document_digest(result),
        "run_manifest_path": str(manifest_path),
        "run_manifest_sha256": _file_digest(manifest_path),
        "run_status": result.run_status,
        "benchmark_set": result.benchmark_set,
        "reviewer": result.reviewer,
        "model": result.model,
        "reviewer_config_sha256": result.metadata.reviewer_config_sha256,
        "pack_id": result.metadata.pack_id,
        "pack_checksum": result.metadata.pack_checksum,
        "snapshot_manifest_digest": result.metadata.snapshot_manifest_digest,
        "evaluation_scope": result.metadata.evaluation_scope,
        "selected_case_id": result.metadata.selected_case_id,
        "case_ids": [case.case_id for case in result.case_results],
        "coverage_rate": result.coverage_rate,
        "eligible_case_count": result.eligible_case_count,
        "completed_case_count": result.completed_case_count,
        "execution_backend": result.execution_backend,
        "comparability_reasons": eligibility_reasons_from_run(result),
        "measurement_protocol": result.measurement_protocol,
        "measurement_protocol_digest": result.measurement_protocol_digest,
        "detection_f_beta": (
            result.deterministic_metrics.detection_f_beta
            if result.deterministic_metrics is not None
            else None
        ),
        "validated_case_rate": (
            result.deterministic_metrics.validated_case_rate
            if result.deterministic_metrics is not None
            else None
        ),
        "total_cost": result.total_cost,
        "total_latency_ms": result.total_latency_ms,
    }


def run_repeated_benchmark(
    benchmark_dir: Path,
    reviewer_factory: Callable[[], BaseReviewer],
    *,
    trials: int,
    mode: Literal["review", "patch", "full"],
    output_dir: Path,
    db_path: Path | None = None,
    persist: bool = True,
    case_id: str | None = None,
    allow_local_execution: bool = False,
    seed: int | None = None,
) -> dict[str, Any]:
    if trials < 1:
        raise ValueError("trials must be positive")
    order = list(range(trials))
    random.Random(seed).shuffle(order)
    results: list[tuple[int, RunResult]] = []
    for trial_index in order:
        results.append(
            (
                trial_index,
                run_benchmark(
                    benchmark_dir,
                    reviewer_factory(),
                    output_dir=output_dir,
                    db_path=db_path,
                    persist=persist,
                    mode=mode,
                    case_id=case_id,
                    allow_local_execution=allow_local_execution,
                ),
            )
        )
    protocol_reasons = _protocol_reasons([result for _, result in results])
    comparable = not protocol_reasons
    digests = {
        result.measurement_protocol_digest
        for _, result in results
        if result.measurement_protocol_digest is not None
    }
    common_digest = next(iter(digests)) if len(digests) == 1 else None
    ordered_results = [result for _, result in results]
    if comparable:
        detection = [
            result.deterministic_metrics.detection_f_beta
            for result in ordered_results
            if result.deterministic_metrics is not None
        ]
        validated = [
            result.deterministic_metrics.validated_case_rate
            for result in ordered_results
            if result.deterministic_metrics is not None
            and result.deterministic_metrics.validated_case_rate is not None
        ]
        costs = [float(result.total_cost) for result in ordered_results]
        latencies = [float(result.total_latency_ms) for result in ordered_results]
        aggregate: dict[str, Any] | None = {
            "detection_f_beta": _metric_stats(detection),
            "validated_case_rate": _metric_stats(validated),
            "total_cost": _metric_stats(costs),
            "total_latency_ms": _metric_stats(latencies),
            "complete_runs": sum(result.run_status == "complete" for result in ordered_results),
        }
    else:
        aggregate = None
    if not comparable:
        claim = "not_comparable"
    elif trials < MIN_DESCRIPTIVE_TRIALS:
        claim = "exploratory_trials_below_five"
    else:
        claim = "descriptive_trials_not_a_model_ranking"
    return {
        "schema": "arena.repeated-evaluation/2",
        "claim": claim,
        "protocol_status": "accepted" if comparable else "rejected",
        "protocol_reasons": protocol_reasons,
        "protocol_digest": common_digest,
        "minimum_descriptive_trials": MIN_DESCRIPTIVE_TRIALS,
        "trust_boundary": "descriptive_runs_are_not_official_rankings",
        "benchmark_dir": str(benchmark_dir),
        "mode": mode,
        "case_id": case_id,
        "trial_count": trials,
        "trial_order": order,
        "seed": seed,
        "runs": [_run_record(result, trial_index, output_dir) for trial_index, result in results],
        "aggregate": aggregate,
        "limitations": [
            "Trials describe this authored corpus only; they do not establish "
            "frontier-model quality.",
            "Temperature zero and a fixed seed do not make hosted model outputs deterministic.",
            "A protocol mismatch, incomplete run, missing evidence identity, or mixed "
            "population is not aggregated.",
            "No model ranking should be published without a pre-registered corpus "
            "and independent verification.",
        ],
    }
