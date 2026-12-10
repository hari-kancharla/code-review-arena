from __future__ import annotations

import csv
import hashlib
import json
import os
import shutil
import tempfile
from collections.abc import Iterable, Iterator, Mapping
from datetime import UTC, datetime
from pathlib import Path

from arena.core.models import RunResult
from arena.experiments.models import ExperimentDetail
from arena.experiments.repository import ExperimentRepository
from arena.storage.repository import RunRepository

MANIFEST_FILENAME = "manifest.json"


class ExportError(ValueError):
    pass


def export_experiment(
    experiment_id: str,
    output_dir: Path,
    db_path: Path,
    *,
    public: bool = False,
) -> dict[str, object]:
    if output_dir.exists() or output_dir.is_symlink():
        raise ExportError(f"Export destination already exists: {output_dir}")
    repository = ExperimentRepository(db_path)
    detail = repository.get(experiment_id)
    if public and detail.visibility != "public":
        raise ExportError("Experiment is private; change visibility before public export")
    run_repository = RunRepository(db_path)
    runs: dict[str, RunResult] = {}
    memberships: dict[str, Mapping[str, object]] = {}
    for membership in detail.runs:
        run = run_repository.get(membership.run_id)
        if run is None:
            raise ExportError(f"Run disappeared during export: {membership.run_id}")
        runs[membership.run_id] = run
        memberships[membership.run_id] = membership.model_dump(mode="json")
    output_dir.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f".{output_dir.name}.", dir=output_dir.parent))
    try:
        result = _write_experiment_export(
            experiment_id,
            staging,
            detail,
            runs,
            memberships,
            public=public,
        )
        for path in staging.rglob("*"):
            if path.is_file():
                os.chmod(path, 0o600)
        if output_dir.exists() or output_dir.is_symlink():
            raise ExportError(f"Export destination already exists: {output_dir}")
        os.replace(staging, output_dir)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return {
        **result,
        "output_dir": str(output_dir),
    }


def _write_experiment_export(
    experiment_id: str,
    output_dir: Path,
    detail: ExperimentDetail,
    runs: dict[str, RunResult],
    memberships: dict[str, Mapping[str, object]],
    *,
    public: bool,
) -> dict[str, object]:
    generated_at = datetime.now(UTC).isoformat()
    experiment_payload = detail.model_dump(mode="json")
    if public:
        experiment_payload.pop("runs", None)
    _write_json(
        output_dir / "experiment.json",
        {
            "generated_at": generated_at,
            "visibility": "public" if public else "private",
            "experiment": experiment_payload,
        },
    )
    _write_csv(output_dir / "variants.csv", detail)
    _write_jsonl(output_dir / "trials.jsonl", memberships.values())
    _write_jsonl(output_dir / "cases.jsonl", _case_rows(runs, memberships, public=public))
    if not public:
        _write_jsonl(
            output_dir / "private-evidence.jsonl",
            _private_evidence_rows(runs, memberships),
        )
    manifest = _write_manifest(output_dir, experiment_id, generated_at, public)
    return {
        "experiment_id": experiment_id,
        "public": public,
        "file_count": manifest["entry_count"],
        "manifest_sha256": manifest["manifest_sha256"],
    }


def _case_rows(
    runs: dict[str, RunResult],
    memberships: dict[str, Mapping[str, object]],
    *,
    public: bool,
) -> Iterator[dict[str, object]]:
    for run_id, run in runs.items():
        membership = memberships[run_id]
        for case in run.case_results:
            row = {
                "run_id": run_id,
                "variant_id": membership["variant_id"],
                "trial_index": membership["trial_index"],
                "case_id": case.case_id,
                "score": case.score,
                "bug_found": case.bug_found,
                "correct_file": case.correct_file,
                "correct_line": case.correct_line,
                "false_positive_count": case.false_positive_count,
                "patch_provided": case.patch_provided,
                "patch_applied": case.patch_applied,
                "tests_ran": case.tests_ran,
                "tests_passed": case.tests_passed,
                "test_evidence_scope": case.test_evidence_scope,
                "pre_review_execution_backend": case.pre_review_execution_backend,
                "pre_review_evidence_revealed": run.metadata.pre_review_evidence_revealed,
                "junit_report_sha256": case.junit_report_sha256,
                "junit_node_ids_sha256": case.junit_node_ids_sha256,
                "junit_test_count": case.junit_test_count,
                "deterministic_pass": case.deterministic_pass,
                "failure_reasons": case.failure_reasons,
                "runner_attested": membership["attestation_ok"],
            }
            if not public:
                row.update(
                    {
                        "title": case.title,
                        "category": case.category,
                        "severity": case.severity,
                        "execution_backend": case.execution_backend,
                        "execution_image_id": case.execution_image_id,
                        "patch_sha256": case.patch_sha256,
                    }
                )
            yield row


def _private_evidence_rows(
    runs: dict[str, RunResult],
    memberships: dict[str, Mapping[str, object]],
) -> Iterator[dict[str, object]]:
    for run_id, run in runs.items():
        membership = memberships[run_id]
        for case in run.case_results:
            yield {
                "run_id": run_id,
                "variant_id": membership["variant_id"],
                "trial_index": membership["trial_index"],
                "case_id": case.case_id,
                "raw_response": case.response.raw_response,
                "raw_suggested_patch": case.raw_suggested_patch,
                "scored_findings": [
                    finding.model_dump(mode="json") for finding in case.scored_findings
                ],
                "validator_results": case.validator_results,
                "test_stdout_tail": case.test_stdout_tail,
                "test_stderr_tail": case.test_stderr_tail,
            }


def _write_csv(output: Path, detail: ExperimentDetail) -> None:
    fields = [
        "variant_id",
        "name",
        "role",
        "reviewer",
        "model",
        "mode",
        "run_count",
        "policy_eligible_run_count",
        "runner_attested_run_count",
        "validated_case_rate",
        "validated_ci_low",
        "validated_ci_high",
    ]
    with output.open("x", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for aggregate in detail.aggregates:
            validated = next(
                metric for metric in aggregate.metrics if metric.name == "validated_case_rate"
            )
            writer.writerow(
                {
                    "variant_id": aggregate.variant.id,
                    "name": aggregate.variant.name,
                    "role": aggregate.variant.role,
                    "reviewer": aggregate.variant.reviewer,
                    "model": aggregate.variant.model,
                    "mode": aggregate.variant.mode,
                    "run_count": aggregate.run_count,
                    "policy_eligible_run_count": aggregate.policy_eligible_run_count,
                    "runner_attested_run_count": aggregate.runner_attested_run_count,
                    "validated_case_rate": validated.mean,
                    "validated_ci_low": validated.ci_low,
                    "validated_ci_high": validated.ci_high,
                }
            )


def _write_json(path: Path, value: object) -> None:
    with path.open("x", encoding="utf-8") as handle:
        json.dump(value, handle, indent=2, sort_keys=True)
        handle.write("\n")


def _write_jsonl(path: Path, rows: Iterable[Mapping[str, object]]) -> None:
    with path.open("x", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, sort_keys=True, separators=(",", ":")))
            handle.write("\n")


def _write_manifest(
    output_dir: Path,
    experiment_id: str,
    generated_at: str,
    public: bool,
) -> dict[str, object]:
    entries = []
    total_bytes = 0
    for path in sorted(item for item in output_dir.rglob("*") if item.is_file()):
        relative = path.relative_to(output_dir).as_posix()
        if relative == MANIFEST_FILENAME:
            continue
        data = path.read_bytes()
        total_bytes += len(data)
        entries.append(
            {"path": relative, "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
        )
    manifest = {
        "schema": "arena.experiment-export/1",
        "experiment_id": experiment_id,
        "generated_at": generated_at,
        "visibility": "public" if public else "private",
        "entry_count": len(entries),
        "total_bytes": total_bytes,
        "entries": entries,
    }
    _write_json(output_dir / MANIFEST_FILENAME, manifest)
    canonical = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return {
        **manifest,
        "manifest_sha256": hashlib.sha256(canonical).hexdigest(),
    }
