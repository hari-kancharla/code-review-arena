"""Recover interrupted pilot evidence into a new directory without reviewer execution."""

from __future__ import annotations

import json
import os
import tempfile
from copy import deepcopy
from pathlib import Path
from typing import Any

from arena.core import limits
from arena.review_eval.adjudication import (
    Adjudication,
    adjudication_template,
    load_scored_evaluation,
    score_review_evaluation,
)
from arena.review_eval.artifacts import digest, read_document, write_document
from arena.review_eval.models import ReviewDataset
from arena.review_eval.pilot import refresh_review_pilot
from arena.review_eval.pilot_plan import read_pilot_plan
from arena.review_eval.runner import context_for, finish_evaluation, input_digest


def write_checkpoint(path: Path, capture: dict[str, Any]) -> None:
    """Persist a complete capture binding, even before its first response."""
    document = {
        "schema": "arena.review-pilot-checkpoint/1",
        "capture": capture,
        "sha256": digest(capture),
    }
    body = json.dumps(document, indent=2, sort_keys=True, allow_nan=False).encode() + b"\n"
    if len(body) > limits.REVIEW_DATASET_BYTES:
        raise ValueError("pilot checkpoint exceeds the byte limit")
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            dir=path.parent, prefix=".checkpoint-", delete=False
        ) as stream:
            temporary = Path(stream.name)
            stream.write(body)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _recover_checkpoint(path: Path) -> tuple[dict[str, Any], list[str]]:
    saved = read_document(path)
    if saved.get("schema") != "arena.review-pilot-checkpoint/1":
        raise ValueError("legacy checkpoint lacks a bound capture; original evidence was preserved")
    capture = deepcopy(saved["capture"])
    if digest(capture) != saved.get("sha256"):
        raise ValueError("checkpoint evidence digest mismatch")
    dataset = ReviewDataset.model_validate(capture["dataset_snapshot"])
    rows = capture["results"]
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise ValueError("checkpoint results must be a list")
    by_id = {row["id"]: row for row in rows}
    ids = {example.id for example in dataset.examples}
    if len(by_id) != len(rows) or set(by_id) - ids:
        raise ValueError("checkpoint has duplicate or unknown examples")
    missing = []
    for example in dataset.examples:
        if example.id not in by_id:
            missing.append(example.id)
            by_id[example.id] = {
                "id": example.id,
                "input_sha256": input_digest(context_for(example, "recovery")),
                "status": "unavailable",
                "parse_status": "invalid",
                "findings": [],
                "raw_response": None,
                "response_sha256": None,
                "latency_ms": None,
                "reason": "interrupted_or_not_collected; recovery did not retry the reviewer",
            }
    capture["results"] = [by_id[example.id] for example in dataset.examples]
    return finish_evaluation(capture), missing


def recover_review_pilot(source: Path, output: Path) -> dict[str, Any]:
    """Validate every source before exporting; absent responses never become clean reviews."""
    if output.exists() or output.is_symlink():
        raise ValueError("recovery requires a new output directory")
    if source.resolve() == output.resolve() or source.resolve() in output.resolve().parents:
        raise ValueError("recovery output must be outside the source directory")
    saved = read_pilot_plan(source)
    plan = saved["plan"]
    selected = []
    for trial in range(1, plan["trials"] + 1):
        for index, arm in enumerate(("baseline", "candidate")):
            stem = f"{arm}-{trial:02}"
            final = source / f"{stem}.json"
            partial = source / f"{stem}.partial.json"
            path = final if final.exists() or final.is_symlink() else partial
            if path.is_symlink():
                raise ValueError("recovery inputs cannot be symlinks")
            if not path.is_file():
                raise ValueError(f"missing bound capture: {stem}")
            selected.append((trial, index, stem, path, path == partial))
    if sum(path.stat().st_size for _, _, _, path, _ in selected) > limits.REVIEW_DATASET_BYTES:
        raise ValueError("combined recovery captures exceed the byte limit")
    exports = []
    recovered: list[dict[str, Any]] = []
    for trial, index, stem, path, is_partial in selected:
        report, missing = (
            _recover_checkpoint(path) if is_partial else (load_scored_evaluation(path), [])
        )
        capture = report["capture"]
        alternate = source / f"{stem}.partial.json"
        if not is_partial and (alternate.exists() or alternate.is_symlink()):
            if alternate.is_symlink():
                raise ValueError("recovery inputs cannot be symlinks")
            checkpoint_report, _ = _recover_checkpoint(alternate)
            if checkpoint_report["evidence_sha256"] != report["evidence_sha256"]:
                raise ValueError("completed capture conflicts with its checkpoint")
        fingerprint = {key: capture["reviewer"][key] for key in ("name", "model", "config_sha256")}
        if (
            capture["plan_sha256"] != saved["sha256"]
            or type(capture["trial"]) is not int
            or capture["trial"] != trial
            or capture["dataset"]["sha256"] != plan["dataset_sha256"]
            or [row["id"] for row in capture["results"]] != plan["example_ids"]
            or fingerprint != plan["reviewers"][index]
            or capture["scoring_policy"] != plan["scoring_policy"]
            or capture["context_policy"] != plan["context_policy"]
        ):
            raise ValueError("recovery capture differs from the frozen pilot plan")
        template = adjudication_template(report)
        sidecar = source / f"{stem}.adjudication.json"
        if sidecar.exists() or sidecar.is_symlink():
            if sidecar.is_symlink():
                raise ValueError("recovery judgments cannot be symlinks")
            template = read_document(sidecar)
            judgments = Adjudication.model_validate(template)
            if (
                judgments.evaluation_sha256 != report["evidence_sha256"]
                or judgments.dataset_sha256 != plan["dataset_sha256"]
            ):
                raise ValueError("recovery judgments differ from the captured evidence")
            score_review_evaluation(report, template)
        exports.append((stem, report, template))
        recovered.extend(
            {"trial": trial, "arm": ("baseline", "candidate")[index], "example_id": example}
            for example in missing
        )
    output.mkdir(parents=True, exist_ok=False)
    write_document(output / "plan.json", saved)
    for stem, report, template in exports:
        write_document(output / f"{stem}.json", report)
        write_document(output / f"{stem}.adjudication.json", template)
    result = refresh_review_pilot(output)
    write_document(
        output / "recovery.json",
        {
            "schema": "arena.review-pilot-recovery/1",
            "plan_sha256": saved["sha256"],
            "execution_performed": False,
            "unavailable_unrecorded_attempts": recovered,
            "source_unchanged": True,
            "scope": (
                "Unrecorded attempts may have been in flight. "
                "None were retried or credited as clean reviews."
            ),
        },
    )
    return result
