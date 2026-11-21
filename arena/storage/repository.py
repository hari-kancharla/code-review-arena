"""Persistence operations for run results and API reads."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from arena.core.errors import StorageError
from arena.core.limits import RUN_DOCUMENT_BYTES
from arena.core.models import RunResult
from arena.reports.leaderboard import eligibility_reasons_from_run
from arena.storage.db import connect

MAX_RUN_DOCUMENT_BYTES = RUN_DOCUMENT_BYTES


class RunRepository:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path

    @staticmethod
    def serialize_run(run: RunResult) -> str:
        document = json.dumps(run.model_dump(mode="json"))
        if len(document.encode("utf-8")) > MAX_RUN_DOCUMENT_BYTES:
            raise StorageError("run document exceeds the storage byte limit")
        return document

    @classmethod
    def validate_document_size(cls, run: RunResult) -> None:
        cls.serialize_run(run)

    def save(self, run: RunResult) -> None:
        document = self.serialize_run(run)
        metrics = run.deterministic_metrics
        with connect(self.db_path) as db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute(
                "SELECT run_json FROM runs WHERE id = ?", (run.run_id,)
            ).fetchone()
            if existing is not None:
                stored = RunResult.model_validate_json(existing["run_json"])
                if _run_digest(stored) != _run_digest(run):
                    raise ValueError(f"run_id already exists with different content: {run.run_id}")
                return
            db.execute(
                """INSERT OR IGNORE INTO runs
                   (id, reviewer, model, benchmark_set, started_at, completed_at,
                    total_score, total_cost, total_latency_ms, beta, deterministic_precision,
                    deterministic_recall, deterministic_f1, deterministic_f_beta,
                    detection_precision, detection_recall, detection_f1, detection_f_beta,
                    validated_precision, validated_recall, validated_f1, validated_f_beta,
                    deterministic_pass_rate,
                    patch_apply_rate, test_pass_rate, structural_pass_rate,
                    false_positives_per_case, cost_per_true_positive, cost_per_validated_fix,
                     latency_per_case_ms, static_analysis_backend,
                     schema_version, run_status, execution_backend, eligible_case_count,
                    completed_case_count, failed_case_count, skipped_case_count, coverage_rate,
                    validated_case_rate,
                    run_json)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                           ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                           ?, ?, ?, ?, ?, ?, ?, ?, ?,
                           ?, ?)""",
                (
                    run.run_id,
                    run.reviewer,
                    run.model,
                    run.benchmark_set,
                    run.started_at.isoformat(),
                    run.completed_at.isoformat(),
                    run.total_score,
                    run.total_cost,
                    run.total_latency_ms,
                    run.beta,
                    metrics.detection_precision if metrics else None,
                    metrics.detection_recall if metrics else None,
                    metrics.detection_f1 if metrics else None,
                    metrics.detection_f_beta if metrics else None,
                    metrics.detection_precision if metrics else None,
                    metrics.detection_recall if metrics else None,
                    metrics.detection_f1 if metrics else None,
                    metrics.detection_f_beta if metrics else None,
                    metrics.validated_precision if metrics else None,
                    metrics.validated_recall if metrics else None,
                    metrics.validated_f1 if metrics else None,
                    metrics.validated_f_beta if metrics else None,
                    metrics.deterministic_pass_rate if metrics else None,
                    metrics.patch_apply_rate if metrics else None,
                    metrics.test_pass_rate if metrics else None,
                    metrics.structural_pass_rate if metrics else None,
                    metrics.false_positives_per_case if metrics else None,
                    metrics.cost_per_validated_fix if metrics else None,
                    metrics.cost_per_validated_fix if metrics else None,
                    metrics.latency_per_case_ms if metrics else None,
                    run.static_analysis_backend,
                    run.schema_version,
                    run.run_status,
                    run.execution_backend,
                    run.eligible_case_count,
                    run.completed_case_count,
                    run.failed_case_count,
                    run.skipped_case_count,
                    run.coverage_rate,
                    metrics.validated_case_rate if metrics else None,
                    document,
                ),
            )
            db.execute("DELETE FROM case_results WHERE run_id = ?", (run.run_id,))
            for case in run.case_results:
                case_result_id = str(uuid.uuid4())
                parsed = (
                    json.dumps(case.response.parsed_response.model_dump())
                    if case.response.parsed_response
                    else None
                )
                db.execute(
                    """INSERT INTO case_results
                   (id, run_id, case_id, score, bug_found, correct_file, correct_line,
                        false_positive_count, deterministic_pass, patch_provided, patch_applied,
                        tests_ran, tests_passed, structural_validation_ran,
                        structural_validation_passed, failure_reasons_json, patch_error,
                        raw_response, parsed_response)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        case_result_id,
                        run.run_id,
                        case.case_id,
                        case.score,
                        case.bug_found,
                        case.correct_file,
                        case.correct_line,
                        case.false_positive_count,
                        case.deterministic_pass,
                        case.patch_provided,
                        case.patch_applied,
                        case.tests_ran,
                        case.tests_passed,
                        bool(case.validators_run),
                        case.validators_passed,
                        json.dumps(case.failure_reasons),
                        case.patch_error,
                        case.response.raw_response,
                        parsed,
                    ),
                )
                for item in case.scored_findings:
                    finding = item.finding
                    db.execute(
                        """INSERT INTO findings
                           (id, case_result_id, title, category, severity, file, line_start,
                            line_end, summary, suggested_fix, confidence, is_true_positive)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        (
                            str(uuid.uuid4()),
                            case_result_id,
                            finding.title,
                            finding.category,
                            finding.severity,
                            finding.file,
                            finding.line_start,
                            finding.line_end,
                            finding.summary,
                            finding.suggested_fix or "",
                            finding.confidence,
                            item.is_true_positive,
                        ),
                    )
                for validator in case.validator_results:
                    db.execute(
                        """INSERT INTO validator_results
                           (id, case_result_id, validator_name, passed, confidence, message,
                            evidence_json, error)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                        (
                            str(uuid.uuid4()),
                            case_result_id,
                            validator["name"],
                            validator["passed"],
                            validator["confidence"],
                            validator["message"],
                            json.dumps(validator["evidence"]),
                            validator.get("error"),
                        ),
                    )

    def list_run_ids(self, *, limit: int | None = None) -> set[str]:
        with connect(self.db_path) as db:
            if limit is None:
                rows = db.execute("SELECT id FROM runs").fetchall()
            else:
                rows = db.execute("SELECT id FROM runs ORDER BY id LIMIT ?", (limit,)).fetchall()
            return {str(row["id"]) for row in rows}

    def run_digests(
        self,
        *,
        limit: int | None = None,
        offset: int = 0,
        max_bytes: int | None = None,
    ) -> dict[str, str]:
        with connect(self.db_path) as db:
            if max_bytes is not None:
                if limit is None:
                    summary = db.execute(
                        "SELECT COALESCE(SUM(length(CAST(run_json AS BLOB))), 0) AS total FROM runs"
                    ).fetchone()
                else:
                    summary = db.execute(
                        "SELECT COALESCE(SUM(length(CAST(run_json AS BLOB))), 0) AS total "
                        "FROM (SELECT run_json FROM runs ORDER BY id LIMIT ? OFFSET ?)",
                        (limit, offset),
                    ).fetchone()
                if int(summary["total"]) > max_bytes:
                    raise StorageError("database run documents exceed the byte budget")
            if limit is None:
                rows = db.execute("SELECT id, run_json FROM runs ORDER BY id").fetchall()
            else:
                rows = db.execute(
                    "SELECT id, run_json FROM runs ORDER BY id LIMIT ? OFFSET ?",
                    (limit, offset),
                ).fetchall()
        return {
            str(row["id"]): _run_digest(RunResult.model_validate_json(row["run_json"]))
            for row in rows
        }

    def import_run(self, run: RunResult) -> None:
        self.save(run)

    def reserve_imports(self, run_ids: list[str], *, max_runs: int) -> list[str]:
        requested = sorted(set(run_ids))
        if not requested:
            return []
        now = time.time()
        reserved: list[str] = []
        with connect(self.db_path) as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                "DELETE FROM run_import_reservations WHERE expires_at <= ?",
                (now,),
            )
            existing_count = int(
                db.execute("SELECT COUNT(*) AS count FROM runs").fetchone()["count"]
            )
            reserved_count = int(
                db.execute("SELECT COUNT(*) AS count FROM run_import_reservations").fetchone()[
                    "count"
                ]
            )
            if existing_count + reserved_count + len(requested) > max_runs:
                raise StorageError("storage import exceeds its run-count safety limit")
            placeholders = ",".join("?" for _ in requested)
            existing_ids = {
                str(row["id"])
                for row in db.execute(
                    f"SELECT id FROM runs WHERE id IN ({placeholders})",
                    requested,
                ).fetchall()
            }
            try:
                for run_id in requested:
                    if run_id in existing_ids:
                        continue
                    db.execute(
                        "INSERT INTO run_import_reservations (run_id, expires_at) VALUES (?, ?)",
                        (run_id, now + 3600),
                    )
                    reserved.append(run_id)
            except sqlite3.IntegrityError as exc:
                raise StorageError("storage import run is already reserved") from exc
        return reserved

    def release_imports(self, run_ids: list[str]) -> None:
        if not run_ids:
            return
        placeholders = ",".join("?" for _ in run_ids)
        with connect(self.db_path) as db:
            db.execute(
                f"DELETE FROM run_import_reservations WHERE run_id IN ({placeholders})",
                run_ids,
            )

    def list_runs(
        self,
        *,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[dict[str, object]]:
        with connect(self.db_path) as db:
            query = (
                "SELECT id, reviewer, model, benchmark_set, total_score, total_cost, "
                "total_latency_ms, completed_at, beta, deterministic_precision, "
                "deterministic_recall, deterministic_f1, deterministic_f_beta, patch_apply_rate, "
                "test_pass_rate, structural_pass_rate, false_positives_per_case, "
                "cost_per_true_positive, detection_precision, detection_recall, detection_f1, "
                "detection_f_beta, validated_precision, validated_recall, validated_f1, "
                "validated_f_beta, validated_case_rate, deterministic_pass_rate, "
                "cost_per_validated_fix, latency_per_case_ms, "
                # Validity columns travel with the metrics: without them the runs
                # page had nothing to judge trust by and derived its badge from
                # validated_case_rate alone, so a run the harness rejected (a
                # tampered pack, where the tampering is what made every case
                # "pass") rendered as a green "Validated".
                "schema_version, run_status, execution_backend, static_analysis_backend, "
                "coverage_rate, "
                "completed_case_count, failed_case_count, skipped_case_count, "
                "eligible_case_count "
                "FROM runs"
            )
            if limit is None:
                rows = db.execute(query).fetchall()
            else:
                rows = db.execute(
                    query + " ORDER BY julianday(completed_at) DESC, id DESC LIMIT ? OFFSET ?",
                    (limit, offset),
                ).fetchall()
        return [
            dict(row)
            for row in sorted(
                rows,
                key=lambda row: (_timestamp(row["completed_at"]), str(row["id"])),
                reverse=True,
            )
        ]

    def get(
        self,
        run_id: str,
        *,
        max_bytes: int | None = None,
    ) -> RunResult | None:
        with connect(self.db_path) as db:
            if max_bytes is not None:
                size = db.execute(
                    "SELECT length(CAST(run_json AS BLOB)) AS size FROM runs WHERE id = ?",
                    (run_id,),
                ).fetchone()
                if size is not None and int(size["size"]) > max_bytes:
                    raise StorageError("run document exceeds the byte budget")
            row = db.execute("SELECT run_json FROM runs WHERE id = ?", (run_id,)).fetchone()
        return RunResult.model_validate_json(row["run_json"]) if row else None

    def leaderboard(
        self,
        *,
        include_unverified: bool = False,
        limit: int | None = None,
        offset: int = 0,
        scan_limit: int | None = None,
        max_scan_bytes: int | None = None,
    ) -> list[dict[str, object]]:
        # Reads the stored run JSON directly rather than rebuilding the full nested
        # RunResult/CaseResult object graph: a leaderboard row is a summary, so this
        # stays responsive with hundreds of runs.
        with connect(self.db_path) as db:
            if max_scan_bytes is not None:
                if scan_limit is None:
                    summary = db.execute(
                        "SELECT COALESCE(SUM(length(CAST(run_json AS BLOB))), 0) AS total FROM runs"
                    ).fetchone()
                else:
                    summary = db.execute(
                        "SELECT COALESCE(SUM(length(CAST(run_json AS BLOB))), 0) AS total "
                        "FROM (SELECT run_json FROM runs "
                        "ORDER BY julianday(completed_at) DESC, id DESC LIMIT ?)",
                        (scan_limit + 1,),
                    ).fetchone()
                if int(summary["total"]) > max_scan_bytes:
                    raise StorageError("leaderboard run documents exceed the byte budget")
            if scan_limit is None:
                rows = db.execute(
                    "SELECT id, run_json, completed_at FROM runs "
                    "ORDER BY julianday(completed_at) DESC, id DESC"
                ).fetchall()
            else:
                rows = db.execute(
                    "SELECT id, run_json, completed_at FROM runs "
                    "ORDER BY julianday(completed_at) DESC, id DESC LIMIT ?",
                    (scan_limit + 1,),
                ).fetchall()
        if scan_limit is not None and len(rows) > scan_limit:
            raise StorageError("leaderboard scan limit reached before ranking completed")
        if scan_limit is not None:
            rows = rows[:scan_limit]
        rows = sorted(
            rows,
            key=lambda row: (_timestamp(row["completed_at"]), str(row["id"])),
            reverse=True,
        )
        latest: dict[tuple[str, str, str, str | None, str, str, str], dict[str, Any]] = {}
        history: dict[tuple[str, str, str, str | None, str, str, str], int] = {}
        verification: dict[tuple[str, str, str, str | None, str, str, str], list[str]] = {}
        for row in rows:
            try:
                raw_data = json.loads(row["run_json"])
                if not isinstance(raw_data, dict):
                    continue
                raw_metadata = raw_data.get("metadata") or {}
                if not isinstance(raw_metadata, dict):
                    continue
                invalid_trust_type = (
                    "schema_version" in raw_data and type(raw_data["schema_version"]) is not int
                ) or (
                    "coverage_rate" in raw_data
                    and type(raw_data["coverage_rate"]) not in {int, float}
                )
                for field in (
                    "pack_digest_externally_verified",
                    "reviewer_oracle_reachable",
                    "metadata_assisted",
                    "test_assisted",
                    "snapshot_integrity_verified",
                    "execution_identity_verified",
                    "reviewer_containerized",
                    "non_exact_output_used",
                ):
                    if field in raw_metadata and type(raw_metadata[field]) not in {
                        bool,
                        type(None),
                    }:
                        invalid_trust_type = True
                        break
                if invalid_trust_type:
                    continue
                run = RunResult.model_validate(raw_data)
            except (json.JSONDecodeError, ValidationError, TypeError):
                continue
            data = run.model_dump(mode="json")
            # Shared eligibility policy (same as leaderboard_rows / leaderboard_eligible):
            # complete v2, Docker-backed, full coverage, externally verified pack. Runs
            # that fall short are preserved in storage but never ranked by default.
            metadata = data.get("metadata") or {}
            inspection_reasons = eligibility_reasons_from_run(
                run, include_unverified=include_unverified
            )
            if inspection_reasons:
                continue
            verification_reasons = eligibility_reasons_from_run(run)
            # Include the pack: the same reviewer/model/mode on different packs are
            # distinct results and must not overwrite each other.
            pack_identity = (
                metadata.get("snapshot_manifest_digest")
                or metadata.get("pack_checksum")
                or f"legacy:{data['run_id']}"
            )
            reviewer_identity = metadata.get("reviewer_config_sha256") or f"legacy:{data['run_id']}"
            key = (
                data["benchmark_set"],
                str(pack_identity),
                data["reviewer"],
                data.get("model"),
                data.get("mode", "review"),
                str(reviewer_identity),
                str(metadata.get("evaluation_scope", "full-pack")),
            )
            history[key] = history.get(key, 0) + 1
            if key not in latest:
                latest[key] = data
                verification[key] = verification_reasons

        summaries: list[dict[str, object]] = []
        for key, data in latest.items():
            case_results = data.get("case_results") or []
            metrics = data.get("deterministic_metrics")
            # Count passes over the SAME population validated_case_rate is computed
            # on. Counting every case put a fraction next to the rate that
            # disagreed with it, and silently re-included the cases the rate
            # excludes for having no runnable suite.
            eligible_cases = [
                case
                for case in case_results
                if (case.get("deterministic_case_score") or {}).get("validation_eligible")
            ]
            deterministic_passes = sum(
                case.get("deterministic_pass") is True for case in eligible_cases
            )
            validated_eligible_case_count = (
                metrics.get("validated_eligible_case_count") if isinstance(metrics, dict) else None
            )
            if validated_eligible_case_count is None and isinstance(metrics, dict):
                validated_rate = metrics.get("validated_case_rate")
                if (
                    isinstance(validated_rate, (int, float))
                    and validated_rate > 0
                    and deterministic_passes > 0
                ):
                    validated_eligible_case_count = round(deterministic_passes / validated_rate)
            summaries.append(
                {
                    "reviewer": data["reviewer"],
                    "model": data.get("model") or "",
                    "mode": data.get("mode", "review"),
                    "benchmark_set": data["benchmark_set"],
                    "pack_checksum": (data.get("metadata") or {}).get("pack_checksum"),
                    "pack_snapshot_digest": (data.get("metadata") or {}).get(
                        "snapshot_manifest_digest"
                    ),
                    "evaluation_scope": (data.get("metadata") or {}).get(
                        "evaluation_scope", "full-pack"
                    ),
                    "reviewer_config_sha256": (data.get("metadata") or {}).get(
                        "reviewer_config_sha256"
                    ),
                    "score": data["total_score"],
                    "bugs_found": data["bugs_found"],
                    "case_count": len(case_results),
                    "false_positives": data["false_positives"],
                    "cost": data["total_cost"],
                    "latency_ms": data["total_latency_ms"],
                    "run_id": data["run_id"],
                    "history_count": history[key],
                    "completed_at": data["completed_at"],
                    "deterministic_passes": deterministic_passes,
                    # The denominator that pass count belongs over, so a consumer
                    # never has to pair it with case_count and get a fraction the
                    # rate beside it contradicts.
                    "validated_eligible_case_count": validated_eligible_case_count,
                    "deterministic_metrics": metrics,
                    # Whether this row would survive the DEFAULT (comparable) policy.
                    # With include_unverified the result set mixes both, so the row has
                    # to carry its own status or a consumer cannot label it honestly.
                    "verified": not verification[key],
                    "verification_reasons": verification[key],
                }
            )

        def _validated(summary: dict[str, object]) -> float:
            metrics = summary["deterministic_metrics"]
            value = metrics.get("validated_case_rate") if isinstance(metrics, dict) else None
            return value if isinstance(value, (int, float)) else -1.0

        summaries.sort(key=_validated, reverse=True)
        return summaries[offset : offset + limit] if limit is not None else summaries


def _run_digest(run: RunResult) -> str:
    canonical = json.dumps(
        run.model_dump(mode="json"),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _timestamp(value: str) -> float:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return 0.0
    normalized = parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)
    return normalized.timestamp()
