"""Prepare a public-record replay, not a fresh model evaluation or a clean-PR corpus.

All downloads stay in the requested output directory. No credentials are used. The
selection is frozen by change size/repository before producer findings are loaded.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import re
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any

import httpx

from arena.core import limits
from arena.core.errors import ValidationError
from arena.core.models import Finding, ReviewResult
from arena.review_eval.adjudication import adjudication_template, score_review_evaluation
from arena.review_eval.artifacts import digest, read_document, write_document
from arena.review_eval.models import ReviewDataset
from arena.review_eval.runner import context_for, input_digest
from arena.reviewers.strict_json import strict_loads
from arena.security.paths import validate_case_id, validate_relative_path

REVISION = "12e9d1aadbe7ddf4a480c6bd4ffb6ae37c7bcb67"


def prepare(
    output: Path, *, revision: str = REVISION, count: int = 20, cache_dir: Path | None = None
) -> dict[str, Any]:
    if not re.fullmatch(r"[a-f0-9]{40}", revision):
        raise ValueError("source revision must be a full commit SHA")
    if output.exists() and any(output.iterdir()):
        raise ValueError("use an empty output directory")
    output.mkdir(parents=True, exist_ok=True)
    downloads: dict[str, str] = {}

    def fetch(url: str, path: Path, *, maximum: int = limits.REVIEW_DATASET_BYTES) -> bytes:
        if cache_dir is not None and (cache_dir / path.relative_to(output)).is_file():
            raw = (cache_dir / path.relative_to(output)).read_bytes()
            if len(raw) > maximum:
                raise ValueError("cached download exceeds the byte limit")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)
            downloads[url] = hashlib.sha256(raw).hexdigest()
            return raw
        with httpx.stream("GET", url, timeout=30, follow_redirects=True) as response:
            response.raise_for_status()
            chunks = []
            size = 0
            for chunk in response.iter_bytes():
                size += len(chunk)
                if size > maximum:
                    raise ValueError(f"download exceeds limit: {url}")
                chunks.append(chunk)
        raw = b"".join(chunks)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
        downloads[url] = hashlib.sha256(raw).hexdigest()
        return raw

    def upstream(path: str) -> bytes:
        return fetch(
            f"https://raw.githubusercontent.com/review-bench/ReviewBench/{revision}/{path}",
            output / "source" / path,
        )

    manifest = strict_loads(upstream("corpus/manifest.json").decode())
    upstream("LICENSE")
    selected = []
    repositories = set()
    for pr in sorted(
        manifest, key=lambda p: (p["lines_added"] + p["lines_removed"], p["nwo"], p["pr_number"])
    ):
        if pr["nwo"] not in repositories and pr["files_changed"] <= 10:
            selected.append(
                {
                    k: pr[k]
                    for k in (
                        "nwo",
                        "pr_number",
                        "base",
                        "head",
                        "title",
                        "language",
                        "lines_added",
                        "lines_removed",
                        "files_changed",
                    )
                }
            )
            repositories.add(pr["nwo"])
        if len(selected) == count:
            break
    if len(selected) != count:
        raise ValueError("not enough eligible original PRs")
    write_document(
        output / "selection.json",
        {
            "revision": revision,
            "pull_requests": selected,
            "rule": "smallest changed-line count, unique repositories, at most 10 files; "
            "frozen before loading findings",
        },
    )

    def materialize(pr: dict[str, Any]) -> dict[str, Any]:
        if not re.fullmatch(r"[A-Za-z0-9_-]+/[A-Za-z0-9_.-]+", pr["nwo"]):
            raise ValueError("unsupported source repository name")
        if any(not re.fullmatch(r"[a-f0-9]{40}", pr[field]) for field in ("base", "head")):
            raise ValueError("PR source revisions must be full commit SHAs")
        key = validate_case_id(f"{pr['nwo'].replace('/', '_')}_{pr['pr_number']}-{pr['head'][:8]}")
        golden = strict_loads(upstream(f"golden/{key}.json").decode())
        mirror = "review-bench/" + pr["nwo"].replace("/", "_")
        compare_url = f"https://api.github.com/repos/{mirror}/compare/{pr['base']}...{pr['head']}"
        comparison = strict_loads(
            fetch(compare_url, output / "source" / f"{key}.compare.json").decode()
        )
        if comparison["merge_base_commit"]["sha"] != pr["base"]:
            raise ValueError(f"manifest base is not the comparison merge base: {key}")
        files = {}
        diffs = []
        omitted = []
        for entry in comparison["files"]:
            path = entry["filename"]
            patch = entry.get("patch")
            if patch:
                diffs.append(f"diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n{patch}\n")
            if entry["status"] != "removed":
                try:
                    validate_relative_path(path)
                except ValidationError:
                    omitted.append(path)
                    continue
                raw = fetch(
                    f"https://raw.githubusercontent.com/{mirror}/{pr['head']}/{path}",
                    output / "source" / "head" / key / path,
                )
                files[path] = raw.decode("utf-8")
        if not diffs or not files and not omitted:
            raise ValueError(f"cannot construct a text PR context: {key}")
        example = {
            "id": key,
            "repository": pr["nwo"],
            "pull_request": pr["pr_number"],
            "base_revision": pr["base"],
            "head_revision": pr["head"],
            "title": pr["title"],
            "stack": [pr["language"]],
            "diff": "".join(diffs),
            "relevant_files": files,
            "context_status": "unavailable" if omitted else "available",
            "context_error": "unsupported_context_paths" if omitted else None,
            "omitted_files": omitted,
            "issues": [],
            "clean_negative": False,
            "label_status": "uncertain",
            "label_provenance": {
                "adjudicator": "published-benchmark-labels",
                "adjudicated_at": date.today().isoformat(),
                "method": "published_benchmark",
                "source_ref": f"https://github.com/review-bench/ReviewBench/blob/{revision}/golden/{key}.json",
            },
        }
        return {"example": example, "golden": golden}

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        materialized = list(pool.map(materialize, selected))
    dataset = ReviewDataset.model_validate(
        {"schema_version": "1", "examples": [m["example"] for m in materialized]}
    )
    write_document(output / "dataset.json", dataset.model_dump(mode="json"))
    producers = Counter(
        f["producer"]
        for m in materialized
        for f in m["golden"]["findings"]
        if f.get("producer", "").startswith(("llm_review:", "ccr:"))
    )
    names = [
        name for name, _ in sorted(producers.items(), key=lambda item: (-item[1], item[0]))[:2]
    ]
    if len(names) != 2:
        raise ValueError("two published producers are required")
    for arm, producer in zip(("baseline", "candidate"), names, strict=True):
        records = []
        labels = {}
        for example, source in zip(dataset.examples, materialized, strict=True):
            original = [f for f in source["golden"]["findings"] if f.get("producer") == producer]
            findings = [
                Finding(
                    title=f["message"][:100],
                    summary=f["message"],
                    category=f["category"],
                    severity=f["severity"],
                    file=f["file"],
                    line_start=f["start_line"],
                    line_end=f["end_line"],
                    evidence=f["message"],
                    confidence=1.0,
                )
                for f in original
            ]
            # No record is not an empty review. Published findings are not a full response archive.
            raw = (
                ReviewResult(
                    findings=findings,
                    overall_risk="medium",
                    review_summary="Reconstructed from published finding records; "
                    "original response and context unknown.",
                ).model_dump_json()
                if original
                else None
            )
            records.append(
                {
                    "input_sha256": input_digest(context_for(example, "replay-import")),
                    "raw_response": raw,
                }
            )
            labels[example.id] = [
                {
                    "finding_sha256": digest(f.model_dump(mode="json")),
                    "published_verdict": source_f.get("tp_fp"),
                    "rationale": source_f.get("tp_fp_justification") or "No published rationale.",
                    "source_ref": example.label_provenance.source_ref,
                }
                for f, source_f in zip(findings, original, strict=True)
            ]
        write_document(
            output / f"{arm}.replay.json",
            {
                "schema_version": "1",
                "reviewer": producer,
                "source_ref": f"https://github.com/review-bench/ReviewBench/tree/{revision}/golden",
                "coverage": "published_findings_only",
                "records": records,
            },
        )
        write_document(output / f"{arm}.published-labels.json", labels)
    result = {
        "source_revision": revision,
        "dataset_sha256": digest(dataset.model_dump(mode="json")),
        "unique_pr_count": len(dataset.examples),
        "producers": names,
        "downloads": downloads,
        "limitations": [
            "This reconstructs published finding records; original complete responses "
            "and fresh model calls are not supplied.",
            "Original reviewer context, sampling and latency are unknown.",
            "Required response fields title, confidence and overall risk are "
            "normalization placeholders, not original model metadata; they do not award credit.",
            "No complete deduplicated issue inventory or independently verified clean PRs "
            "are supplied.",
            "All PR labels remain uncertain; headline precision, recall and false-alarm "
            "comparisons must remain withheld.",
            "The small-change selection is for pipeline calibration; "
            "it is not representative of all PRs.",
        ],
    }
    write_document(output / "provenance.json", result)
    return result


def apply_published_labels(inputs: Path, evaluation_dir: Path) -> dict[str, Any]:
    """Import published decisions by finding digest, without claiming human review here."""
    for arm in ("baseline", "candidate"):
        labels = read_document(inputs / f"{arm}.published-labels.json")
        archive = read_document(inputs / f"{arm}.replay.json")
        path = evaluation_dir / f"{arm}-01.json"
        report = read_document(path)
        config = report["capture"]["reviewer"]["config"]
        if config.get("archive_sha256") != digest(archive):
            raise ValueError("published labels must refer to the replay archive actually evaluated")
        document = adjudication_template(report)
        document.update(method="published_labels", assessor="published-benchmark-label-import")
        for decision in document["decisions"]:
            source = labels[decision["example_id"]][decision["finding_index"]]
            if source["finding_sha256"] != decision["finding_sha256"]:
                raise ValueError("published label is bound to a different finding")
            verdict = source["published_verdict"]
            decision.update(
                verdict={"tp": "novel_issue", "fp": "false_positive"}.get(verdict, "uncertain"),
                rationale=source["rationale"],
                evidence=source["source_ref"],
            )
        write_document(evaluation_dir / f"{arm}-01.published-adjudication.json", document)
        write_document(path, score_review_evaluation(report, document))
    from arena.review_eval.pilot import refresh_review_pilot

    return refresh_review_pilot(evaluation_dir)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--source-revision", default=REVISION)
    parser.add_argument("--count", type=int, default=20, choices=range(2, 31))
    parser.add_argument("--reuse-downloads-from", type=Path)
    parser.add_argument(
        "--score-pilot",
        type=Path,
        help="Import published labels into an existing replay; no model calls.",
    )
    args = parser.parse_args()
    if args.score_pilot is not None:
        result = apply_published_labels(args.output_dir, args.score_pilot)
        print(
            json.dumps({"status": result["status"], "unique_pr_count": result["unique_pr_count"]})
        )
        raise SystemExit(0)
    result = prepare(
        args.output_dir,
        revision=args.source_revision,
        count=args.count,
        cache_dir=args.reuse_downloads_from,
    )
    print(
        json.dumps(
            {k: result[k] for k in ("source_revision", "unique_pr_count", "producers")}, indent=2
        )
    )
