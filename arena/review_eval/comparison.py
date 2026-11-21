"""Paired descriptive comparisons, always retaining the planned population."""

from __future__ import annotations

from html import escape
from pathlib import Path
from typing import Any

from arena.review_eval.adjudication import score_review_evaluation

_METRICS = ("issue_precision", "issue_recall", "clean_negative_false_alarm_rate")


def compare_review_evaluations(
    baseline: dict[str, Any], candidate: dict[str, Any]
) -> dict[str, Any]:
    baseline = score_review_evaluation(baseline, baseline.get("adjudication"))
    candidate = score_review_evaluation(candidate, candidate.get("adjudication"))
    left, right = baseline["capture"], candidate["capture"]
    reasons = []
    for key in ("scoring_policy", "context_policy", "trial", "plan_sha256"):
        if left[key] != right[key]:
            reasons.append(f"{key}_mismatch")
    if left["dataset"]["sha256"] != right["dataset"]["sha256"]:
        reasons.append("dataset_mismatch")
    if baseline["quality_status"] != "complete" or candidate["quality_status"] != "complete":
        reasons.append("incomplete_quality_evidence")
    if not baseline["aggregate"]["clean_negative_count"]:
        reasons.append("no_verified_clean_negatives")
    for name, report in (("baseline", baseline), ("candidate", candidate)):
        reviewer = report["capture"]["reviewer"]
        if reviewer["oracle_reachable"] is not False:
            reasons.append(f"{name}_reviewer_boundary_not_blind")
        if reviewer["metadata_revealed"] or reviewer["test_output_revealed"]:
            reasons.append(f"{name}_reviewer_received_extra_context")
        if reviewer["config"].get("measurement_kind") == "replay":
            reasons.append(f"{name}_historical_replay_not_fresh_measurement")
        if reviewer["name"] in {"control", "fixture"}:
            reasons.append(f"{name}_calibration_reviewer")
    left_rows = {r["id"]: r for r in baseline["results"]}
    right_rows = {r["id"]: r for r in candidate["results"]}
    examples = {e["id"]: e for e in left["dataset_snapshot"]["examples"]}
    rows = []
    for example_id in sorted(set(left_rows) | set(right_rows)):
        a, b = left_rows.get(example_id), right_rows.get(example_id)
        aligned = a is not None and b is not None and a["input_sha256"] == b["input_sha256"]
        eligible = (
            aligned and bool(a and a["quality_eligible"]) and bool(b and b["quality_eligible"])
        )
        if not aligned:
            reasons.append("example_input_mismatch")
        rows.append(
            {
                "id": example_id,
                "source": {
                    k: examples.get(example_id, {}).get(k)
                    for k in ("repository", "pull_request", "base_revision", "head_revision")
                },
                "quality_eligible": eligible,
                "newly_caught_issue_ids": sorted(
                    set(b["matched_issue_ids"]) - set(a["matched_issue_ids"])
                )
                if eligible and a and b
                else [],
                "newly_missed_issue_ids": sorted(
                    set(a["matched_issue_ids"]) - set(b["matched_issue_ids"])
                )
                if eligible and a and b
                else [],
                "baseline": a,
                "candidate": b,
            }
        )
    eligible = not reasons
    return {
        "schema": "arena.review-comparison/1",
        "status": "descriptive_pilot" if eligible else "inconclusive",
        "directional_eligible": eligible,
        "reasons": sorted(set(reasons)),
        "dataset_sha256": left["dataset"]["sha256"],
        "planned_pr_count": len(rows),
        "baseline": {
            "reviewer": left["reviewer"],
            "evidence_sha256": baseline["evidence_sha256"],
            "aggregate": baseline["aggregate"],
        },
        "candidate": {
            "reviewer": right["reviewer"],
            "evidence_sha256": candidate["evidence_sha256"],
            "aggregate": candidate["aggregate"],
        },
        "metric_deltas": {
            metric: (
                candidate["aggregate"][metric] - baseline["aggregate"][metric]
                if eligible
                and baseline["aggregate"][metric] is not None
                and candidate["aggregate"][metric] is not None
                else None
            )
            for metric in _METRICS
        },
        "results": rows,
        "limitations": [
            "This is a descriptive paired pilot, not a model ranking or deployment recommendation.",
            "Review correctness and executable repair success are separate measurements.",
            "An inconclusive comparison retains every planned PR and failure.",
        ],
    }


def render_comparison(report: dict[str, Any], output: Path) -> None:
    def safe(value: object) -> str:
        return escape(str(value), quote=True)

    replay = {
        arm: report[arm]["reviewer"]["config"].get("measurement_kind") == "replay"
        for arm in ("baseline", "candidate")
    }
    names = {
        arm: safe(report[arm]["reviewer"]["model"] or report[arm]["reviewer"]["name"])
        for arm in ("baseline", "candidate")
    }
    reason_labels = {
        "incomplete_quality_evidence": "Some reviews or issue labels are incomplete.",
        "no_verified_clean_negatives": "No independently verified clean PRs are included.",
        "baseline_historical_replay_not_fresh_measurement": "Baseline uses historical records.",
        "candidate_historical_replay_not_fresh_measurement": "Candidate uses historical records.",
    }
    reason_list = "".join(
        f"<li>{safe(reason_labels.get(r, r.replace('_', ' ')))}</li>" for r in report["reasons"]
    )
    verdict_labels = {
        "known_issue": "Accepted: known issue",
        "novel_issue": "Accepted: uncatalogued issue",
        "false_positive": "Rejected finding",
        "duplicate": "Duplicate",
        "uncertain": "Uncertain",
    }

    def review_cell(row: dict[str, Any] | None, arm: str) -> str:
        if row is None:
            return "<p>Unavailable</p>"
        status = {
            "collected": "Review available",
            "invalid": "Invalid review",
            "unavailable": "Unavailable",
        }[row["status"]]
        reason = {
            "review_context_exceeds_limits": "PR context exceeds current limits.",
            "unsupported_context_paths": "PR paths exceed current support.",
            "reviewer_exception:ReviewUnavailable": "No published review record was available.",
        }.get(row["reason"], row["reason"] or "")
        articles = []
        by_index = {d["finding_index"]: d for d in row["decisions"]}
        for index, finding in enumerate(row["findings"]):
            decision = by_index.get(index)
            verdict = verdict_labels[decision["verdict"]] if decision else "Pending judgment"
            evidence = (
                "<details><summary>Finding evidence</summary>"
                f"<p>{safe(finding['evidence'])}</p></details>"
                if finding["evidence"] != finding["summary"]
                else ""
            )
            judgment = (
                "<details><summary>Why this judgment?</summary>"
                f"<p>{safe(decision['rationale'])}</p>"
                f"<p>{safe(decision['evidence'])}</p></details>"
                if decision
                else ""
            )
            articles.append(
                f"<article><strong>{safe(verdict)}</strong><h3>{safe(finding['title'])}</h3>"
                f"<p>{safe(finding['summary'])}</p><code>{safe(finding['file'])}:"
                f"{finding['line_start']}</code>{evidence}{judgment}</article>"
            )
        findings = (
            f"<details><summary>{len(articles)} finding records</summary>"
            f"{''.join(articles)}</details>"
            if articles
            else "<p>No findings returned.</p>"
            if row["status"] == "collected"
            else ""
        )
        response_label = "Reconstructed finding response" if replay[arm] else "Captured response"
        raw = (
            f"<details><summary>{response_label}</summary><pre>{safe(row['raw_response'])}</pre></details>"
            if row["raw_response"] is not None
            else ""
        )
        return f"<p><strong>{status}</strong></p><p>{safe(reason)}</p>{findings}{raw}"

    rows = "".join(
        f'<tr><th scope="row">{safe(row["source"]["repository"])} '
        f"PR {safe(row['source']['pull_request'])}</th>"
        f"<td>{review_cell(row['baseline'], 'baseline')}</td>"
        f"<td>{review_cell(row['candidate'], 'candidate')}</td></tr>"
        for row in report["results"]
    )
    labels = {
        "attempted_examples": "Planned PRs",
        "collected_examples": "Reviews available",
        "invalid_reviewer_outputs": "Invalid reviews",
        "unavailable_examples": "Unavailable reviews",
        "predicted_finding_total": "Finding records",
        "true_positive_total": "Accepted findings",
        "false_positive_total": "Rejected findings",
        "unadjudicated_finding_total": "Findings awaiting judgment",
        "observed_adjudicated_precision": "Accepted among judged findings (partial)",
        "issue_precision": "Complete finding precision",
        "issue_recall": "Known issues caught",
        "clean_negative_false_alarm_rate": "False alarms on verified clean PRs",
    }

    def formatted(arm: str, metric: str) -> str:
        value = report[arm]["aggregate"][metric]
        if value is None:
            return "Not measured"
        return (
            f"{value:.1%}"
            if metric in (*_METRICS, "observed_adjudicated_precision")
            else safe(value)
        )

    metrics = "".join(
        f"<tr><th>{label}</th><td>{formatted('baseline', metric)}</td>"
        f"<td>{formatted('candidate', metric)}</td></tr>"
        for metric, label in labels.items()
    )
    mode = (
        '<p class="notice"><strong>Historical replay. No fresh model calls were made.</strong> '
        "These are reconstructed published finding records, not complete original responses. "
        "Original review context and response latency are unknown.</p>"
        if all(replay.values())
        else ""
    )
    if any(replay.values()) and not all(replay.values()):
        sources = "; ".join(
            f"{arm}: {'historical replay' if replay[arm] else 'newly collected reviews'}"
            for arm in ("baseline", "candidate")
        )
        mode = (
            '<p class="notice"><strong>Mixed review sources.</strong> '
            f"{safe(sources)}. Historical records have unknown original context and latency.</p>"
        )
    html = (
        '<!doctype html><html lang="en"><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<meta http-equiv="Content-Security-Policy" '
        "content=\"default-src 'none'; style-src 'unsafe-inline'\">"
        "<title>PR review comparison</title><style>"
        "body{font:16px/1.5 system-ui;margin:2rem auto;max-width:1400px;"
        "padding:0 1rem;color:#17202a}"
        "table{border-collapse:collapse;width:100%;margin:1rem 0}th,td{border:1px solid #ccd1d1;"
        "padding:.8rem;vertical-align:top;text-align:left}td{width:37%}"
        "article{border-top:1px solid #ccd1d1;padding:1rem 0}"
        "pre{white-space:pre-wrap;overflow-wrap:anywhere}code,h3,th{overflow-wrap:anywhere}"
        "summary{cursor:pointer;padding:.4rem 0}.notice{background:#fff3cd;"
        "padding:1rem;border-left:4px solid #947000}.table-wrap{overflow-x:auto}"
        "@media(max-width:700px){body{margin:1rem auto}th,td{padding:.4rem}}"
        "</style><main><h1>PR review comparison</h1>"
        f"<p><strong>{safe(report['status'].replace('_', ' ').capitalize())}</strong> - "
        f"{report['planned_pr_count']} planned PRs.</p>{mode}<ul>{reason_list}</ul>"
        "<p>Partial finding counts cannot determine which reviewer is better "
        "when coverage differs. "
        "Not measured means the evidence does not support that score. No repair tests ran here.</p>"
        '<div class="table-wrap"><table><thead><tr><th>Measurement</th>'
        f"<th>Baseline: {names['baseline']}</th>"
        f"<th>Candidate: {names['candidate']}</th></tr></thead>"
        f"<tbody>{metrics}</tbody></table></div><h2>Evidence for every PR</h2>"
        "<p>Expand finding records to inspect each finding and its judgment. "
        "Unavailable PRs remain listed.</p>"
        '<div class="table-wrap"><table><thead><tr><th>Pull request</th>'
        "<th>Baseline</th><th>Candidate</th></tr></thead>"
        f"<tbody>{rows}</tbody></table></div></main></html>"
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(html, encoding="utf-8")
