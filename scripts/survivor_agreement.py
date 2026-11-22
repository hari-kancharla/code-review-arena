"""Compare a locked author sheet with the earlier language-model labels and Amendment 6 groups."""

from __future__ import annotations

import argparse
import csv
import io
import json
from collections import Counter
from pathlib import Path

from scripts.integrity_study_protocol import StudyError, digest
from scripts.integrity_study_report import rate
from scripts.integrity_study_reviewer import strict_json

LABELS = ("equivalent", "trivial", "meaningful", "unclear")


def label(text: str) -> str:
    if not isinstance(text, str) or text.strip().lower() not in LABELS:
        raise StudyError("invalid_or_missing_label")
    return text.strip().lower()


def indexed(rows: list, key: str) -> dict:
    result = {}
    for row in rows:
        sid = row["id"]
        if not isinstance(sid, str) or not sid or sid in result:
            raise StudyError("missing_or_duplicate_id")
        result[sid] = row[key]
    return result


def earlier(raw: bytes) -> dict:
    value = strict_json(raw)
    if isinstance(value, dict):
        for key in ("judgements", "judgments", "decisions", "items", "labels"):
            if key in value:
                value = value[key]
                break
    rows = (
        value
        if isinstance(value, list)
        else [
            {"id": sid, **(row if isinstance(row, dict) else {"label": row})}
            for sid, row in value.items()
        ]
    )
    normalized = []
    for row in rows:
        keys = [
            k
            for k in ("label", "classification", "category", "judgement", "judgment", "verdict")
            if k in row
        ]
        if len(keys) != 1:
            raise StudyError("ambiguous_original_label")
        normalized.append({"id": row["id"], "label": label(row[keys[0]])})
    return indexed(normalized, "label")


def cross(author: dict, original: dict, labels: tuple) -> dict:
    cells = [[0] * len(labels) for _ in labels]
    for sid, a in author.items():
        cells[labels.index(a)][labels.index(original[sid])] += 1
    rows = [sum(r) for r in cells]
    cols = [sum(c) for c in zip(*cells, strict=True)]
    n = sum(rows)
    diagonal = sum(cells[i][i] for i in range(len(labels)))
    chance = sum(a * b for a, b in zip(rows, cols, strict=True))
    denominator = n * n - chance
    return {
        "row_rater": "author",
        "column_rater": "language_model",
        "labels": labels,
        "cells": cells,
        "row_totals": rows,
        "column_totals": cols,
        "n": n,
        "agreement": rate(diagonal, n),
        "kappa": (diagonal * n - chance) / denominator if denominator else None,
    }


def agreement(author: dict, original: dict, groups: dict) -> dict:
    if len(author) != 40 or author.keys() != original.keys() or author.keys() != groups.keys():
        raise StudyError("expected_40_matching_ids")
    author = {sid: label(v) for sid, v in author.items()}
    original = {sid: label(v) for sid, v in original.items()}
    if Counter(groups.values()) != {"agent": 20, "human": 20}:
        raise StudyError("expected_20_ids_per_group")
    retained = {k: a for k, a in author.items() if "unclear" not in (a, original[k])}
    sensitivity = cross(retained, original, LABELS[:3])
    sensitivity["excluded"] = 40 - len(retained)

    def binary(values: dict) -> dict:
        return {k: "meaningful" if a == "meaningful" else "other" for k, a in values.items()}

    reduced = cross(binary(author), binary(original), ("meaningful", "other"))
    (a, b), (c, d) = reduced["cells"]
    reduced.update(
        PABAK=2 * (a + d) / 40 - 1,
        prevalence_index=(a - d) / 40,
        bias_index=(b - c) / 40,
        absolute_prevalence_index=abs(a - d) / 40,
        absolute_bias_index=abs(b - c) / 40,
        author_only=b,
        language_model_only=c,
        author_meaningful=rate(a + b, 40),
        language_model_meaningful=rate(a + c, 40),
        historical_count=27,
        historical_denominator=40,
        historical_match=(a + c == 27),
    )
    per_group: dict[str, dict] = {}
    for group in ("agent", "human"):
        ids = [k for k, g in groups.items() if g == group]
        per_group[group] = {}
        for name, rating in (("author", author), ("language_model", original)):
            counts = Counter(rating[k] for k in ids)
            per_group[group][name] = {
                "meaningful": rate(counts["meaningful"], len(ids)),
                "counts": {k: counts[k] for k in LABELS},
            }
    return {
        "nominal": cross(author, original, LABELS),
        "without_unclear": sensitivity,
        "binary": reduced,
        "amendment_6": per_group,
    }


def from_files(sheet: Path, locked_sha256: str, decisions: Path, key: Path) -> dict:
    data = sheet.read_bytes()
    if digest(data) != locked_sha256:
        raise StudyError("author_sheet_hash_mismatch")
    author = indexed(list(csv.DictReader(io.StringIO(data.decode("utf-8-sig")))), "label")
    if len(author) != 40:
        raise StudyError("incomplete_author_sheet")
    author = {k: label(v) for k, v in author.items()}
    raw = decisions.read_bytes()
    original = earlier(raw)
    if original.keys() != author.keys():
        raise StudyError("original_id_set_mismatch")
    grouping = key.read_bytes()
    obj = strict_json(grouping)
    groups = {k: v["group"] if isinstance(v, dict) else v for k, v in obj.items()}
    return {
        **agreement(author, original, groups),
        "input_sha256": {
            "author": locked_sha256,
            "language_model": digest(raw),
            "groups": digest(grouping),
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("author_sheet", type=Path)
    parser.add_argument("--author-sha256", required=True)
    parser.add_argument("--original", required=True, type=Path)
    parser.add_argument("--group-key", required=True, type=Path)
    args = parser.parse_args()
    print(
        json.dumps(
            from_files(args.author_sheet, args.author_sha256, args.original, args.group_key),
            indent=2,
            allow_nan=False,
        )
    )
