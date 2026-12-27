"""Read finished reviews back out of Inspect logs."""

from __future__ import annotations

import hashlib

from inspect_ai.log import list_eval_logs, read_eval_log


def load_reviews(log_dir: str) -> list[dict]:
    """One row per (reviewer model, case). The newest scored sample wins."""
    rows: dict[str, dict] = {}
    for info in sorted(list_eval_logs(log_dir), key=lambda i: i.mtime or 0):
        log = read_eval_log(info)
        if log.eval.task.split("/")[-1] != "arena_review":
            continue
        model = log.eval.model.split("/")[-1]
        for sample in log.samples or []:
            score = (sample.scores or {}).get("hidden_tests")
            if score is None or sample.error:
                continue
            meta = score.metadata or {}
            review_id = f"{model}/{sample.id}"
            rows[review_id] = {
                "review_id": review_id,
                # Short, model-free id so a human can label without knowing who wrote it.
                "item": hashlib.sha256(review_id.encode()).hexdigest()[:8],
                "model": model,
                "case": str(sample.id),
                "pack": sample.metadata.get("pack"),
                "transcript_id": sample.uuid,
                "pr_diff": sample.metadata.get("pr_diff", ""),
                "patch": meta.get("patch", ""),
                "report": score.answer or "",
                "fixed": bool(meta.get("fixed")),
            }
    return sorted(rows.values(), key=lambda r: r["review_id"])
