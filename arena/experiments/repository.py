from __future__ import annotations

import sqlite3
import statistics
from datetime import UTC, datetime
from pathlib import Path
from typing import cast
from uuid import uuid4

from arena.attestation.runtime import configured_attestation
from arena.core.models import RunResult
from arena.experiments.models import (
    AggregateMetric,
    BaselineSet,
    ExperimentCreate,
    ExperimentDetail,
    ExperimentRunMembership,
    ExperimentSummary,
    ExperimentVariant,
    RunAttach,
    VariantAggregate,
    VariantCreate,
)
from arena.experiments.protocol import protocol_digest, protocol_reasons
from arena.reports.comparison import exact_mcnemar_p_value
from arena.reports.leaderboard import eligibility_reasons_from_run
from arena.storage.db import connect
from arena.storage.repository import RunRepository


class ExperimentNotFound(ValueError):
    pass


class ExperimentConflict(ValueError):
    pass


class ExperimentRepository:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.runs = RunRepository(db_path)

    def create(self, request: ExperimentCreate) -> ExperimentDetail:
        baseline = self.runs.get(request.baseline_run_id)
        if baseline is None:
            raise ExperimentNotFound("Baseline run not found")
        experiment_id = f"exp_{uuid4().hex}"
        variant_id = f"var_{uuid4().hex}"
        now = datetime.now(UTC).isoformat()
        baseline_digest = protocol_digest(baseline)
        with connect(self.db_path) as db:
            db.execute(
                """INSERT INTO experiments
                   (id, name, description, benchmark_set, pack_checksum,
                    snapshot_manifest_digest, protocol_digest, visibility,
                    baseline_variant_id, baseline_run_id, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    experiment_id,
                    request.name,
                    request.description,
                    baseline.benchmark_set,
                    baseline.metadata.pack_checksum,
                    baseline.metadata.snapshot_manifest_digest,
                    baseline_digest,
                    request.visibility,
                    variant_id,
                    baseline.run_id,
                    now,
                ),
            )
            db.execute(
                """INSERT INTO experiment_variants
                   (id, experiment_id, name, reviewer, model, reviewer_config_sha256,
                    mode, role, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    variant_id,
                    experiment_id,
                    "Baseline",
                    baseline.reviewer,
                    baseline.model,
                    baseline.metadata.reviewer_config_sha256,
                    baseline.mode,
                    "baseline",
                    now,
                ),
            )
            db.execute(
                """INSERT INTO experiment_runs
                   (experiment_id, variant_id, run_id, trial_index, created_at)
                   VALUES (?, ?, ?, 0, ?)""",
                (experiment_id, variant_id, baseline.run_id, now),
            )
        return self.get(experiment_id)

    def list_experiments(self) -> list[ExperimentSummary]:
        with connect(self.db_path) as db:
            rows = db.execute(
                """SELECT e.*,
                   (SELECT COUNT(*) FROM experiment_variants v WHERE v.experiment_id = e.id)
                     AS variant_count,
                   (SELECT COUNT(*) FROM experiment_runs r WHERE r.experiment_id = e.id)
                     AS run_count
                   FROM experiments e ORDER BY e.created_at DESC"""
            ).fetchall()
        return [ExperimentSummary.model_validate(dict(row)) for row in rows]

    def get(self, experiment_id: str) -> ExperimentDetail:
        with connect(self.db_path) as db:
            row = db.execute(
                """SELECT e.*,
                   (SELECT COUNT(*) FROM experiment_variants v WHERE v.experiment_id = e.id)
                     AS variant_count,
                   (SELECT COUNT(*) FROM experiment_runs r WHERE r.experiment_id = e.id)
                     AS run_count
                   FROM experiments e WHERE e.id = ?""",
                (experiment_id,),
            ).fetchone()
            if row is None:
                raise ExperimentNotFound("Experiment not found")
            variant_rows = db.execute(
                "SELECT * FROM experiment_variants WHERE experiment_id = ? ORDER BY created_at",
                (experiment_id,),
            ).fetchall()
            membership_rows = db.execute(
                """SELECT r.* FROM experiment_runs r
                   WHERE r.experiment_id = ? ORDER BY r.variant_id, r.trial_index""",
                (experiment_id,),
            ).fetchall()
        summary = ExperimentSummary.model_validate(dict(row))
        variants = [ExperimentVariant.model_validate(dict(item)) for item in variant_rows]
        memberships: list[ExperimentRunMembership] = []
        runs_by_membership: dict[str, RunResult] = {}
        for item in membership_rows:
            run = self.runs.get(str(item["run_id"]))
            if run is None:
                raise ExperimentConflict(f"Attached run is missing: {item['run_id']}")
            reasons = protocol_reasons(run, summary.protocol_digest)
            trust_reasons = eligibility_reasons_from_run(run)
            attestation = configured_attestation(run)
            memberships.append(
                ExperimentRunMembership(
                    experiment_id=experiment_id,
                    variant_id=str(item["variant_id"]),
                    run_id=run.run_id,
                    trial_index=int(item["trial_index"]),
                    protocol_eligible=not reasons,
                    protocol_reasons=reasons,
                    trust_eligible=not trust_reasons,
                    attestation_ok=(
                        attestation.get("ok") is True if attestation is not None else None
                    ),
                    created_at=datetime.fromisoformat(str(item["created_at"])),
                )
            )
            runs_by_membership[run.run_id] = run
        aggregates = self._aggregates(
            variants,
            memberships,
            runs_by_membership,
            baseline_variant_id=summary.baseline_variant_id,
        )
        return ExperimentDetail(
            **summary.model_dump(),
            variants=variants,
            runs=memberships,
            aggregates=aggregates,
        )

    def add_variant(self, experiment_id: str, request: VariantCreate) -> ExperimentVariant:
        experiment = self._experiment(experiment_id)
        if request.role == "baseline" and experiment.baseline_variant_id is not None:
            raise ExperimentConflict("Experiment already has an immutable baseline")
        variant = ExperimentVariant(
            id=f"var_{uuid4().hex}",
            experiment_id=experiment_id,
            name=request.name,
            reviewer=request.reviewer,
            model=request.model,
            reviewer_config_sha256=request.reviewer_config_sha256,
            mode=request.mode,
            role=request.role,
            created_at=datetime.now(UTC),
        )
        try:
            with connect(self.db_path) as db:
                db.execute(
                    """INSERT INTO experiment_variants
                       (id, experiment_id, name, reviewer, model,
                        reviewer_config_sha256, mode, role, created_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        variant.id,
                        experiment_id,
                        variant.name,
                        variant.reviewer,
                        variant.model,
                        variant.reviewer_config_sha256,
                        variant.mode,
                        variant.role,
                        variant.created_at.isoformat(),
                    ),
                )
        except sqlite3.IntegrityError as exc:
            raise ExperimentConflict("Variant name already exists") from exc
        return variant

    def attach_run(self, experiment_id: str, request: RunAttach) -> ExperimentDetail:
        experiment = self._experiment(experiment_id)
        run = self.runs.get(request.run_id)
        if run is None:
            raise ExperimentNotFound("Run not found")
        with connect(self.db_path) as db:
            variant = db.execute(
                "SELECT * FROM experiment_variants WHERE id = ? AND experiment_id = ?",
                (request.variant_id, experiment_id),
            ).fetchone()
            if variant is None:
                raise ExperimentNotFound("Variant not found")
            if (
                run.reviewer != variant["reviewer"]
                or run.model != variant["model"]
                or run.metadata.reviewer_config_sha256 != variant["reviewer_config_sha256"]
                or run.mode != variant["mode"]
            ):
                raise ExperimentConflict(
                    "Run does not match the variant reviewer/model/config/mode"
                )
            reasons = protocol_reasons(run, experiment.protocol_digest)
            if reasons:
                raise ExperimentConflict("Run protocol is incompatible: " + ", ".join(reasons))
            try:
                db.execute(
                    """INSERT INTO experiment_runs
                       (experiment_id, variant_id, run_id, trial_index, created_at)
                       VALUES (?, ?, ?, ?, ?)""",
                    (
                        experiment_id,
                        request.variant_id,
                        request.run_id,
                        request.trial_index,
                        datetime.now(UTC).isoformat(),
                    ),
                )
            except sqlite3.IntegrityError as exc:
                raise ExperimentConflict(
                    "Run is already attached or trial index is already used"
                ) from exc
        return self.get(experiment_id)

    def set_baseline(self, experiment_id: str, request: BaselineSet) -> ExperimentDetail:
        experiment = self._experiment(experiment_id)
        if experiment.baseline_run_id is not None and experiment.baseline_run_id != request.run_id:
            raise ExperimentConflict("Experiment baseline is immutable")
        with connect(self.db_path) as db:
            row = db.execute(
                """SELECT r.variant_id FROM experiment_runs r
                   WHERE r.experiment_id = ? AND r.run_id = ?""",
                (experiment_id, request.run_id),
            ).fetchone()
            if row is None:
                raise ExperimentNotFound("Baseline run is not attached to this experiment")
            db.execute(
                """UPDATE experiments SET baseline_variant_id = ?, baseline_run_id = ?
                   WHERE id = ?""",
                (row["variant_id"], request.run_id, experiment_id),
            )
        return self.get(experiment_id)

    def _experiment(self, experiment_id: str) -> ExperimentSummary:
        with connect(self.db_path) as db:
            row = db.execute("SELECT * FROM experiments WHERE id = ?", (experiment_id,)).fetchone()
        if row is None:
            raise ExperimentNotFound("Experiment not found")
        return ExperimentSummary.model_validate(
            {
                **dict(row),
                "variant_count": 0,
                "run_count": 0,
            }
        )

    def _aggregates(
        self,
        variants: list[ExperimentVariant],
        memberships: list[ExperimentRunMembership],
        runs: dict[str, RunResult],
        *,
        baseline_variant_id: str | None,
    ) -> list[VariantAggregate]:
        aggregates: list[VariantAggregate] = []
        for variant in variants:
            variant_memberships = [item for item in memberships if item.variant_id == variant.id]
            all_runs = [runs[item.run_id] for item in variant_memberships]
            eligible = [
                runs[item.run_id]
                for item in variant_memberships
                if item.protocol_eligible and item.trust_eligible
            ]
            aggregates.append(
                VariantAggregate(
                    variant=variant,
                    run_count=len(variant_memberships),
                    comparable_run_count=sum(
                        item.protocol_eligible for item in variant_memberships
                    ),
                    policy_eligible_run_count=len(eligible),
                    runner_attested_run_count=sum(
                        item.attestation_ok is True for item in variant_memberships
                    ),
                    attempted_validated_case_rate=_mean_run_metric(all_runs, "validated_case_rate"),
                    validated_case_rate_delta_vs_baseline=None,
                    paired_trial_count=0,
                    paired_discordant_case_count=0,
                    paired_validation_p_value=None,
                    total_cost=sum(run.total_cost for run in eligible),
                    total_latency_ms=sum(run.total_latency_ms for run in eligible),
                    metrics=self._metrics(eligible),
                )
            )
        baseline = next(
            (item for item in aggregates if item.variant.id == baseline_variant_id),
            None,
        )
        if baseline is not None:
            baseline.validated_case_rate_delta_vs_baseline = 0.0
            baseline.paired_trial_count = baseline.policy_eligible_run_count
            baseline.paired_discordant_case_count = 0
            baseline.paired_validation_p_value = 1.0
        baseline_memberships = [
            item
            for item in memberships
            if item.variant_id == baseline_variant_id
            and item.protocol_eligible
            and item.trust_eligible
        ]
        for aggregate in aggregates:
            if aggregate.variant.id == baseline_variant_id or baseline is None:
                continue
            candidate_memberships = [
                item
                for item in memberships
                if item.variant_id == aggregate.variant.id
                and item.protocol_eligible
                and item.trust_eligible
            ]
            paired_trials, improved, regressed = _paired_validation_moves(
                baseline_memberships,
                candidate_memberships,
                runs,
            )
            aggregate.paired_trial_count = paired_trials
            aggregate.paired_discordant_case_count = improved + regressed
            aggregate.paired_validation_p_value = exact_mcnemar_p_value(improved, regressed)
            baseline_rate = _mean_run_metric(
                [runs[item.run_id] for item in baseline_memberships],
                "validated_case_rate",
            )
            candidate_rate = _mean_run_metric(
                [runs[item.run_id] for item in candidate_memberships],
                "validated_case_rate",
            )
            aggregate.validated_case_rate_delta_vs_baseline = (
                candidate_rate - baseline_rate
                if candidate_rate is not None and baseline_rate is not None
                else None
            )
        return aggregates

    def _metrics(self, runs: list[RunResult]) -> list[AggregateMetric]:
        validated_successes = 0
        validated_denominator = 0
        for run in runs:
            for case in run.case_results:
                score = case.deterministic_case_score
                if score is not None and score.validation_eligible:
                    validated_denominator += 1
                    validated_successes += int(score.deterministic_pass)
        trial_rates = [
            run.deterministic_metrics.validated_case_rate
            for run in runs
            if run.deterministic_metrics
            and run.deterministic_metrics.validated_case_rate is not None
        ]
        metrics = [
            AggregateMetric(
                name="validated_case_rate",
                mean=statistics.fmean(trial_rates) if trial_rates else None,
                standard_deviation=_trial_stddev(trial_rates),
                numerator=validated_successes,
                denominator=validated_denominator,
            )
        ]
        for name in (
            "detection_f_beta",
            "test_pass_rate",
            "patch_apply_rate",
            "false_positives_per_case",
            "latency_per_case_ms",
        ):
            values = [
                getattr(run.deterministic_metrics, name)
                for run in runs
                if run.deterministic_metrics is not None
                and getattr(run.deterministic_metrics, name) is not None
            ]
            metrics.append(
                AggregateMetric(
                    name=name,
                    mean=statistics.fmean(values) if values else None,
                    standard_deviation=_trial_stddev(values),
                )
            )
        return metrics


def _mean_run_metric(runs: list[RunResult], metric: str) -> float | None:
    values = [
        cast(float, getattr(run.deterministic_metrics, metric))
        for run in runs
        if run.deterministic_metrics is not None
        and getattr(run.deterministic_metrics, metric) is not None
    ]
    return statistics.fmean(values) if values else None


def _paired_validation_moves(
    baseline_memberships: list[ExperimentRunMembership],
    candidate_memberships: list[ExperimentRunMembership],
    runs: dict[str, RunResult],
) -> tuple[int, int, int]:
    baseline_by_trial = {item.trial_index: runs[item.run_id] for item in baseline_memberships}
    candidate_by_trial = {item.trial_index: runs[item.run_id] for item in candidate_memberships}
    paired_trials = 0
    improved = 0
    regressed = 0
    for trial_index in sorted(set(baseline_by_trial) & set(candidate_by_trial)):
        baseline_cases = {
            case.case_id: case
            for case in baseline_by_trial[trial_index].case_results
            if case.deterministic_case_score and case.deterministic_case_score.validation_eligible
        }
        candidate_cases = {
            case.case_id: case
            for case in candidate_by_trial[trial_index].case_results
            if case.deterministic_case_score and case.deterministic_case_score.validation_eligible
        }
        common_case_ids = set(baseline_cases) & set(candidate_cases)
        if not common_case_ids:
            continue
        paired_trials += 1
        for case_id in common_case_ids:
            baseline_pass = baseline_cases[case_id].deterministic_pass is True
            candidate_pass = candidate_cases[case_id].deterministic_pass is True
            improved += int(candidate_pass and not baseline_pass)
            regressed += int(baseline_pass and not candidate_pass)
    return paired_trials, improved, regressed


def _trial_stddev(values: list[float]) -> float | None:
    return statistics.stdev(values) if len(values) >= 2 else None
