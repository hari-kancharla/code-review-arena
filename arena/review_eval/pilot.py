"""Freeze and execute a small paired pilot using the existing reviewer adapters."""

from __future__ import annotations

import random
import secrets
from collections.abc import Callable
from pathlib import Path
from statistics import mean
from typing import Any

from arena.core import limits
from arena.review_eval.adjudication import adjudication_template, load_scored_evaluation
from arena.review_eval.artifacts import digest, write_document
from arena.review_eval.comparison import compare_review_evaluations, render_comparison
from arena.review_eval.models import ReviewDataset, load_review_dataset
from arena.review_eval.pilot_plan import read_pilot_plan, validate_pilot_plan
from arena.review_eval.runner import (
    CONTEXT_POLICY,
    SCORING_POLICY,
    collect_example,
    finish_evaluation,
    new_capture,
)
from arena.reviewers.base import BaseReviewer


def _prepare_review_pilot(
    dataset_path: Path,
    baseline_factory: Callable[[], BaseReviewer],
    candidate_factory: Callable[[], BaseReviewer],
    *,
    trials: int = 1,
    seed: int = 7,
) -> tuple[ReviewDataset, list[tuple[BaseReviewer, BaseReviewer]], dict[str, Any]]:
    if type(trials) is not int or not 1 <= trials <= 10:
        raise ValueError("pilot trials must be between 1 and 10")
    if type(seed) is not int:
        raise ValueError("pilot seed must be an integer")
    dataset = load_review_dataset(dataset_path)
    if len(dataset.examples) > 100:
        raise ValueError("the comparison pilot is limited to 100 PRs")
    # Freeze all instances/configurations and the entire dataset before any reviewer call.
    instances = [(baseline_factory(), candidate_factory()) for _ in range(trials)]
    fingerprints = [
        {
            "name": reviewer.name,
            "model": reviewer.model,
            "config_sha256": digest(reviewer.safe_config()),
        }
        for reviewer in instances[0]
    ]
    if any(
        [{"name": r.name, "model": r.model, "config_sha256": digest(r.safe_config())} for r in pair]
        != fingerprints
        for pair in instances
    ):
        raise ValueError("reviewer configuration must remain identical across trials")
    rng = random.Random(seed)
    schedule: list[dict[str, Any]] = []
    for trial in range(1, trials + 1):
        ids = [e.id for e in dataset.examples]
        rng.shuffle(ids)
        schedule.extend(
            {
                "trial": trial,
                "example_id": example_id,
                "order": ["baseline", "candidate"]
                if (index + trial) % 2
                else ["candidate", "baseline"],
            }
            for index, example_id in enumerate(ids)
        )
    plan = {
        "schema": "arena.review-pilot-plan/1",
        "dataset_sha256": digest(dataset.model_dump(mode="json")),
        "example_ids": [e.id for e in dataset.examples],
        "trials": trials,
        "seed": seed,
        "planned_calls": len(schedule) * 2,
        "reviewers": fingerprints,
        "scoring_policy": SCORING_POLICY,
        "context_policy": CONTEXT_POLICY,
        "schedule": schedule,
    }
    validate_pilot_plan(plan)
    return dataset, instances, plan


def plan_review_pilot(
    dataset_path: Path,
    baseline_factory: Callable[[], BaseReviewer],
    candidate_factory: Callable[[], BaseReviewer],
    *,
    trials: int = 1,
    seed: int = 7,
) -> dict[str, Any]:
    """Inspect a complete proposed pilot without reviewer calls or file writes."""
    dataset, instances, plan = _prepare_review_pilot(
        dataset_path, baseline_factory, candidate_factory, trials=trials, seed=seed
    )
    return {
        "schema": "arena.review-pilot-preview/1",
        "execution_performed": False,
        "connectivity_checked": False,
        "plan": plan,
        "plan_sha256": digest(plan),
        "unique_pr_count": len(dataset.examples),
        "declared_unavailable_prs": [
            e.id for e in dataset.examples if e.context_status == "unavailable"
        ],
        "reviewers": [
            {
                **fingerprint,
                "arm": arm,
                "api_key_configured": reviewer.safe_config().get("api_key_set"),
                "oracle_reachable": reviewer.oracle_reachable,
                "measurement_kind": reviewer.safe_config().get("measurement_kind", "capture"),
            }
            for arm, reviewer, fingerprint in zip(
                ("baseline", "candidate"), instances[0], plan["reviewers"], strict=True
            )
        ],
        "scope": (
            "Offline setup and population preview. Connectivity, credentials, "
            "model availability and score eligibility are not established."
        ),
    }


def run_review_pilot(
    dataset_path: Path,
    baseline_factory: Callable[[], BaseReviewer],
    candidate_factory: Callable[[], BaseReviewer],
    output_dir: Path,
    *,
    trials: int = 1,
    seed: int = 7,
) -> dict[str, Any]:
    if output_dir.exists() and any(output_dir.iterdir()):
        raise ValueError("use a new output directory; existing evidence is never overwritten")
    dataset, instances, plan = _prepare_review_pilot(
        dataset_path, baseline_factory, candidate_factory, trials=trials, seed=seed
    )
    schedule = plan["schedule"]
    output_dir.mkdir(parents=True, exist_ok=True)
    write_document(output_dir / "plan.json", {"plan": plan, "sha256": digest(plan)})
    from arena.review_eval.recovery import write_checkpoint

    trial_captures = [
        {
            name: new_capture(dataset, reviewer, trial=trial, plan_sha256=digest(plan))
            for name, reviewer in zip(("baseline", "candidate"), pair, strict=True)
        }
        for trial, pair in enumerate(instances, start=1)
    ]
    for trial, captures in enumerate(trial_captures, start=1):
        for arm, capture in captures.items():
            write_checkpoint(output_dir / f"{arm}-{trial:02}.partial.json", capture)
    examples = {e.id: e for e in dataset.examples}
    for trial, pair in enumerate(instances, start=1):
        captures = trial_captures[trial - 1]
        reviewers = dict(zip(("baseline", "candidate"), pair, strict=True))
        rows: dict[str, dict[str, dict[str, Any]]] = {"baseline": {}, "candidate": {}}
        nonces = {name: secrets.token_urlsafe(24) for name in reviewers}
        for step in (s for s in schedule if s["trial"] == trial):
            for arm in step["order"]:
                example = examples[step["example_id"]]
                rows[arm][example.id] = collect_example(example, reviewers[arm], nonces[arm])
                # A crash leaves the frozen plan and every response collected so far on disk.
                captures[arm]["results"] = [
                    rows[arm][e.id] for e in dataset.examples if e.id in rows[arm]
                ]
                captures[arm]["reviewer"]["config_changed_during_run"] = (
                    digest(reviewers[arm].safe_config())
                    != captures[arm]["reviewer"]["config_sha256"]
                )
                write_checkpoint(output_dir / f"{arm}-{trial:02}.partial.json", captures[arm])
        for arm, capture in captures.items():
            capture["results"] = [rows[arm][e.id] for e in dataset.examples]
            capture["reviewer"]["config_changed_during_run"] = (
                digest(reviewers[arm].safe_config()) != capture["reviewer"]["config_sha256"]
            )
            report = finish_evaluation(capture)
            write_document(output_dir / f"{arm}-{trial:02}.json", report)
            write_document(
                output_dir / f"{arm}-{trial:02}.adjudication.json", adjudication_template(report)
            )
            (output_dir / f"{arm}-{trial:02}.partial.json").unlink()
    return refresh_review_pilot(output_dir)


def load_review_pilot(output_dir: Path) -> dict[str, Any]:
    """Recompute a frozen pilot without writing reports or invoking reviewers."""
    saved = read_pilot_plan(output_dir)
    plan = saved["plan"]
    paths = [
        output_dir / f"{arm}-{trial:02}.json"
        for trial in range(1, plan["trials"] + 1)
        for arm in ("baseline", "candidate")
    ]
    for path in paths:
        if path.is_symlink():
            raise ValueError("pilot evaluations cannot be symlinks")
        if not path.is_file():
            raise ValueError(f"missing planned evaluation: {path.name}; pilot is incomplete")
    if sum(path.stat().st_size for path in paths) > limits.REVIEW_DATASET_BYTES:
        raise ValueError("combined pilot captures exceed the byte limit")
    comparisons = []
    for trial in range(1, plan["trials"] + 1):
        reports = []
        for arm_index, arm in enumerate(("baseline", "candidate")):
            path = output_dir / f"{arm}-{trial:02}.json"
            if not path.is_file():
                raise ValueError(f"missing planned evaluation: {path.name}; pilot is incomplete")
            report = load_scored_evaluation(path)
            capture = report["capture"]
            fingerprint = {k: capture["reviewer"][k] for k in ("name", "model", "config_sha256")}
            if (
                capture["plan_sha256"] != saved["sha256"]
                or capture["trial"] != trial
                or capture["dataset"]["sha256"] != plan["dataset_sha256"]
                or [r["id"] for r in capture["results"]] != plan["example_ids"]
                or fingerprint != plan["reviewers"][arm_index]
                or capture["scoring_policy"] != plan["scoring_policy"]
                or capture["context_policy"] != plan["context_policy"]
            ):
                raise ValueError("evaluation does not match the frozen pilot plan")
            reports.append(report)
        comparison = compare_review_evaluations(*reports)
        comparisons.append(comparison)
    report = {
        "schema": "arena.review-pilot/1",
        "plan_sha256": saved["sha256"],
        "status": "descriptive_pilot"
        if all(c["directional_eligible"] for c in comparisons)
        else "inconclusive",
        "unique_pr_count": len(plan["example_ids"]),
        "trial_count": plan["trials"],
        "planned_calls": plan["planned_calls"],
        "comparisons": comparisons,
        "dispersion": {},
    }
    for arm in ("baseline", "candidate"):
        report["dispersion"][arm] = {}
        for metric in ("issue_precision", "issue_recall", "clean_negative_false_alarm_rate"):
            values = [c[arm]["aggregate"][metric] for c in comparisons]
            report["dispersion"][arm][metric] = (
                {
                    "mean": mean(values),
                    "min": min(values),
                    "max": max(values),
                    "trials": len(values),
                }
                if all(v is not None for v in values)
                else None
            )
    return report


def refresh_review_pilot(output_dir: Path) -> dict[str, Any]:
    # Validate every trial before changing any existing report.
    report = load_review_pilot(output_dir)
    comparisons = report["comparisons"]
    for trial, comparison in enumerate(comparisons, start=1):
        write_document(output_dir / f"comparison-{trial:02}.json", comparison)
        render_comparison(comparison, output_dir / f"comparison-{trial:02}.html")
    write_document(output_dir / "pilot.json", report)
    links = "".join(
        f'<li><a href="comparison-{i:02}.html">Trial {i}: inspect every PR</a></li>'
        for i in range(1, len(comparisons) + 1)
    )
    (output_dir / "index.html").write_text(
        '<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" '
        'content="width=device-width, initial-scale=1"><title>PR comparison pilot</title>'
        f"<h1>PR comparison pilot</h1><p>{report['status']}: "
        f"{report['unique_pr_count']} unique PRs, "
        f"{report['trial_count']} trials, {report['planned_calls']} planned review attempts.</p>"
        "<p>Each trial retains failed, unavailable and pending results. Repeats are not additional "
        f"independent PRs. Repair verification is not measured here.</p><ul>{links}</ul>"
        '<p><a href="pilot.json">Full machine-readable report</a></p></html>',
        encoding="utf-8",
    )
    return report
