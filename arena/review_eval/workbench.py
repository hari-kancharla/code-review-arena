"""Blind, offline adjudication of frozen review captures."""

from __future__ import annotations

import hashlib
import json
import random
import secrets
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import Field, StringConstraints, model_validator

from arena.core import limits
from arena.core.models import IsoDate, _StrictExternal
from arena.review_eval.adjudication import (
    Adjudication,
    FindingDecision,
    score_review_evaluation,
    validate_evaluation,
)
from arena.review_eval.artifacts import digest, read_document, write_document

SCHEMA = "arena.review-workbench/1"
_Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=6000)]
_Id = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{24}$")]


class WorkbenchDecision(_StrictExternal):
    item_id: _Id
    verdict: Literal["known_issue", "novel_issue", "false_positive", "duplicate", "uncertain"]
    issue_id: Annotated[str, StringConstraints(min_length=1, max_length=128)] | None = None
    duplicate_of: _Id | None = None
    rationale: _Text
    evidence: _Text

    @model_validator(mode="after")
    def _targets(self) -> WorkbenchDecision:
        if (self.verdict == "known_issue") != (self.issue_id is not None):
            raise ValueError("only known_issue decisions must name an issue")
        if (self.verdict == "duplicate") != (self.duplicate_of is not None):
            raise ValueError("only duplicate decisions must name another finding")
        if self.item_id == self.duplicate_of:
            raise ValueError("a finding cannot duplicate itself")
        return self


class WorkbenchJudgments(_StrictExternal):
    schema_version: Literal["arena.review-workbench-judgments/1"] = Field(alias="schema")
    workbench_sha256: Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]
    assessor: _Text
    method: Literal["human_review", "model_assisted", "calibration", "pending", "published_labels"]
    assessed_at: IsoDate
    decisions: list[WorkbenchDecision] = Field(max_length=100_000)

    @model_validator(mode="after")
    def _unique(self) -> WorkbenchJudgments:
        if len({d.item_id for d in self.decisions}) != len(self.decisions):
            raise ValueError("duplicate workbench decision")
        if self.method == "pending" and any(d.verdict != "uncertain" for d in self.decisions):
            raise ValueError("pending judgments cannot award credit")
        return self


def _document(
    reports: list[dict[str, Any]], seed: int
) -> tuple[dict[str, Any], dict[str, tuple[int, str, int]]]:
    if not 1 <= len(reports) <= 20:
        raise ValueError("a workbench needs between one and twenty evaluations")
    captures = [validate_evaluation(r) for r in reports]
    if sum(len(row["findings"]) for c in captures for row in c["results"]) > 100_000:
        raise ValueError("workbench exceeds the finding limit")
    if len({r["evidence_sha256"] for r in reports}) != len(reports):
        raise ValueError("duplicate evaluation evidence")
    if len({c["dataset"]["sha256"] for c in captures}) != 1:
        raise ValueError("workbench evaluations must use the same frozen dataset")
    rng = random.Random(seed)
    salt = str(rng.getrandbits(256))

    def opaque(*parts: object) -> str:
        return digest([salt, *parts])[:24]

    contexts = []
    for example in captures[0]["dataset_snapshot"]["examples"]:
        contexts.append(
            {
                "id": opaque("context", example["id"]),
                "diff": example["diff"],
                "files": example["relevant_files"],
                "issues": example["issues"],
                "label_status": example["label_status"],
                "context_status": example["context_status"],
                "source": {
                    key: example[key]
                    for key in ("repository", "pull_request", "base_revision", "head_revision")
                },
            }
        )
    attempts = []
    items = []
    bindings = {}
    for source_index, capture in enumerate(captures):
        source_evidence = reports[source_index]["evidence_sha256"]
        for row in capture["results"]:
            review_id = opaque("review", source_index, source_evidence, row["id"])
            context_id = opaque("context", row["id"])
            attempts.append(
                {
                    "id": review_id,
                    "context_id": context_id,
                    "status": row["status"],
                    "parse_status": row["parse_status"],
                    "finding_count": len(row["findings"]),
                }
            )
            for index, finding in enumerate(row["findings"]):
                item_id = opaque("finding", source_index, source_evidence, row["id"], index)
                bindings[item_id] = (source_index, row["id"], index)
                items.append(
                    {
                        "id": item_id,
                        "review_id": review_id,
                        "context_id": context_id,
                        "position": index + 1,
                        "finding": finding,
                    }
                )
    rng.shuffle(items)
    rng.shuffle(attempts)
    rng.shuffle(contexts)
    document = {
        "schema": SCHEMA,
        "source_commitment": digest([salt, [r["evidence_sha256"] for r in reports]]),
        "contexts": contexts,
        "attempts": attempts,
        "items": items,
        "planned_review_count": len(attempts),
        "unique_pr_count": len(contexts),
        "finding_count": len(items),
        "statuses": dict(Counter(a["status"] for a in attempts)),
    }
    return document, bindings


def _render(document: dict[str, Any]) -> str:
    template = Path(__file__).with_name("workbench.html").read_text(encoding="utf-8")
    data = json.dumps(document, ensure_ascii=True, allow_nan=False).replace("<", "\\u003c")
    script = Path(__file__).with_name("workbench.js").read_text(encoding="utf-8")
    import base64

    script_hash = base64.b64encode(hashlib.sha256(script.encode("utf-8")).digest()).decode()
    return (
        template.replace("__SCRIPT__", script)
        .replace("__DIGEST__", digest(document))
        .replace("__SCRIPT_HASH__", script_hash)
        .replace("__DATE__", date.today().isoformat())
        .replace("__DATA__", data)
    )


def create_workbench(
    paths: list[Path], output_dir: Path, *, seed: int | None = None
) -> dict[str, Any]:
    if not 1 <= len(paths) <= 20:
        raise ValueError("a workbench needs between one and twenty evaluations")
    if sum(p.stat().st_size for p in paths) > limits.REVIEW_DATASET_BYTES:
        raise ValueError("combined workbench captures exceed the byte limit")
    reports = [read_document(p) for p in paths]
    if seed is None:
        seed = secrets.randbits(128)
    document, _ = _document(reports, seed)
    rendered = _render(document)
    output_dir.mkdir(parents=True, exist_ok=False)
    for index, report in enumerate(reports):
        write_document(output_dir / f"capture-{index + 1:02}.json", report)
    write_document(
        output_dir / "workbench.json",
        {
            "schema": SCHEMA,
            "seed": seed,
            "source_count": len(reports),
            "capture_evidence_sha256": [r["evidence_sha256"] for r in reports],
            "public_sha256": digest(document),
        },
    )
    (output_dir / "public").mkdir()
    (output_dir / "public/index.html").write_text(rendered, encoding="utf-8")
    return {k: document[k] for k in ("planned_review_count", "unique_pr_count", "finding_count")}


def _load_workbench(
    directory: Path,
) -> tuple[list[dict[str, Any]], dict[str, Any], dict[str, tuple[int, str, int]]]:
    manifest = read_document(directory / "workbench.json")
    if manifest.get("schema") != SCHEMA:
        raise ValueError("unsupported workbench schema")
    count = manifest.get("source_count")
    if type(count) is not int or not 1 <= count <= 20:
        raise ValueError("invalid workbench source count")
    seed = manifest.get("seed")
    if type(seed) is not int:
        raise ValueError("invalid workbench seed")
    paths = [directory / f"capture-{i + 1:02}.json" for i in range(count)]
    if sum(p.stat().st_size for p in paths) > limits.REVIEW_DATASET_BYTES:
        raise ValueError("combined workbench captures exceed the byte limit")
    reports = [read_document(path) for path in paths]
    document, bindings = _document(reports, seed)
    if manifest.get("capture_evidence_sha256") != [r["evidence_sha256"] for r in reports]:
        raise ValueError("workbench source evidence changed after assignment")
    if manifest.get("public_sha256") != digest(document):
        raise ValueError("workbench content changed after assignment")
    return reports, document, bindings


def import_workbench_judgments(
    directory: Path, export_path: Path, output_dir: Path
) -> dict[str, Any]:
    reports, document, bindings = _load_workbench(directory)
    export = WorkbenchJudgments.model_validate(read_document(export_path))
    if export.workbench_sha256 != digest(document):
        raise ValueError("judgments belong to a different workbench")
    by_source: list[list[FindingDecision]] = [[] for _ in reports]
    captures = [r["capture"] for r in reports]
    for decision in export.decisions:
        if decision.item_id not in bindings:
            raise ValueError("judgments name an unknown finding")
        source, example_id, index = bindings[decision.item_id]
        duplicate_of = None
        if decision.duplicate_of is not None:
            target = bindings.get(decision.duplicate_of)
            if target is None or target[:2] != (source, example_id):
                raise ValueError("duplicate target must belong to the same original review")
            duplicate_of = target[2]
        row = next(r for r in captures[source]["results"] if r["id"] == example_id)
        by_source[source].append(
            FindingDecision(
                example_id=example_id,
                finding_index=index,
                finding_sha256=digest(row["findings"][index]),
                verdict=decision.verdict,
                issue_id=decision.issue_id,
                duplicate_of=duplicate_of,
                rationale=decision.rationale,
                evidence=decision.evidence,
            )
        )
    outputs = []
    for report, decisions in zip(reports, by_source, strict=True):
        adjudication = Adjudication(
            schema_version="1",
            rubric="arena.review-adjudication/1",
            evaluation_sha256=report["evidence_sha256"],
            dataset_sha256=report["capture"]["dataset"]["sha256"],
            assessor=export.assessor,
            method=export.method,
            assessed_at=export.assessed_at,
            decisions=decisions,
        )
        # Validate every decision before creating any output directory.
        outputs.append(score_review_evaluation(report, adjudication))
    output_dir.mkdir(parents=True, exist_ok=False)
    for index, output in enumerate(outputs):
        write_document(output_dir / f"scored-{index + 1:02}.json", output)
        write_document(output_dir / f"judgments-{index + 1:02}.json", output["adjudication"])
    summary = {
        "schema": "arena.review-workbench-import/1",
        "workbench_sha256": digest(document),
        "finding_count": len(bindings),
        "decisions_received": len(export.decisions),
        "findings_without_decisions": len(bindings) - len(export.decisions),
        "planned_review_count": document["planned_review_count"],
        "quality_statuses": [r["quality_status"] for r in outputs],
    }
    write_document(output_dir / "import.json", summary)
    return summary


def judgment_agreement(
    evaluation: dict[str, Any], first: dict[str, Any], second: dict[str, Any]
) -> dict[str, Any]:
    """Report conflicts without silently resolving them or claiming independence."""
    a, b = Adjudication.model_validate(first), Adjudication.model_validate(second)
    score_review_evaluation(evaluation, a)
    score_review_evaluation(evaluation, b)
    if a.assessor.casefold() == b.assessor.casefold():
        raise ValueError("agreement needs two different declared assessors")
    left = {(d.example_id, d.finding_index): d for d in a.decisions}
    right = {(d.example_id, d.finding_index): d for d in b.decisions}
    rows = []
    for result in evaluation["capture"]["results"]:
        for index, _ in enumerate(result["findings"]):
            key = (result["id"], index)
            x, y = left.get(key), right.get(key)
            if x is None or y is None or "uncertain" in {x.verdict, y.verdict}:
                status = "pending"
            elif (x.verdict, x.issue_id, x.duplicate_of) == (y.verdict, y.issue_id, y.duplicate_of):
                status = "agreement"
            else:
                status = "conflict"
            rows.append(
                {
                    "example_id": key[0],
                    "finding_index": index,
                    "status": status,
                    "first": x.model_dump(mode="json") if x else None,
                    "second": y.model_dump(mode="json") if y else None,
                }
            )
    counts = Counter(r["status"] for r in rows)
    return {
        "schema": "arena.review-judgment-agreement/1",
        "evaluation_sha256": evaluation["evidence_sha256"],
        "assessors": [a.assessor, b.assessor],
        "methods": [a.method, b.method],
        "declared_human_pair": a.method == b.method == "human_review",
        "assessor_identity_authenticated": False,
        "finding_count": len(rows),
        "counts": dict(counts),
        "findings": rows,
        "decision_agreement_complete": bool(rows) and counts["agreement"] == len(rows),
        "automatic_consensus_or_scoring": False,
    }
