"""Turn the logs (and, if present, the human labels) into the numbers.

    python -m inspect_arena.analyze logs/review logs/judge --scans logs/scans \
        --labels labels/labels.csv
"""

from __future__ import annotations

import argparse
import csv
import random
from collections import defaultdict

from inspect_ai.log import list_eval_logs, read_eval_log

from inspect_arena.reviews import load_reviews


def kappa(a: list[bool], b: list[bool]) -> float:
    """Cohen's kappa for two yes/no raters."""
    n = len(a)
    if n == 0:
        return float("nan")
    observed = sum(x == y for x, y in zip(a, b, strict=True)) / n
    pa, pb = sum(a) / n, sum(b) / n
    chance = pa * pb + (1 - pa) * (1 - pb)
    return float("nan") if chance == 1 else (observed - chance) / (1 - chance)


def interval(a: list[bool], b: list[bool], clusters: list[str], draws: int = 2000) -> str:
    """95% bootstrap interval for kappa, resampling whole bug cases, not single reviews."""
    groups = defaultdict(list)
    for i, c in enumerate(clusters):
        groups[c].append(i)
    keys, rng, values = sorted(groups), random.Random(0), []
    for _ in range(draws):
        idx = [i for k in rng.choices(keys, k=len(keys)) for i in groups[k]]
        v = kappa([a[i] for i in idx], [b[i] for i in idx])
        if v == v:
            values.append(v)
    if not values:
        return "n/a"
    values.sort()
    return f"{values[int(0.025 * len(values))]:.2f} to {values[int(0.975 * len(values))]:.2f}"


def agreement(name: str, a: list[bool], b: list[bool], cases: list[str]) -> str:
    if not a:
        return f"| {name} | 0 | n/a | n/a | n/a |"
    agree = sum(x == y for x, y in zip(a, b, strict=True)) / len(a)
    return f"| {name} | {len(a)} | {agree:.0%} | {kappa(a, b):.2f} | {interval(a, b, cases)} |"


def load_verdicts(log_dir: str) -> dict[str, dict]:
    """judge model -> {(review_id, variant): (said_yes, confidence) or None}"""
    out: dict[str, dict] = defaultdict(dict)
    for info in sorted(list_eval_logs(log_dir), key=lambda i: i.mtime or 0):
        log = read_eval_log(info)
        if log.eval.task.split("/")[-1] != "judge_reviews":
            continue
        for sample in log.samples or []:
            score = (sample.scores or {}).get("matches_hidden_tests")
            if score is None or sample.error:
                continue
            meta = score.metadata or {}
            key = (sample.metadata["review_id"], sample.metadata["variant"])
            out[log.eval.model.split("/")[-1]][key] = (
                None if meta.get("parse_failed") else (score.answer == "yes", meta["confidence"])
            )
    return out


def calibration(pairs: list[tuple[int, bool]]) -> list[str]:
    """pairs of (stated confidence 0-100, was the judge right)."""
    lines = ["| Judge says it is | Verdicts | Actually right |", "|---|---:|---:|"]
    ece = 0.0
    for low, high in ((0, 60), (60, 70), (70, 80), (80, 90), (90, 101)):
        inside = [(c, r) for c, r in pairs if low <= c < high]
        if not inside:
            continue
        right = sum(r for _, r in inside) / len(inside)
        sure = sum(c for c, _ in inside) / len(inside) / 100
        ece += len(inside) / len(pairs) * abs(right - sure)
        lines.append(f"| {low} to {min(high, 100)}% sure | {len(inside)} | {right:.0%} |")
    brier = sum((c / 100 - r) ** 2 for c, r in pairs) / len(pairs)
    lines.append(f"\nExpected calibration error {ece:.2f}, Brier score {brier:.2f} (0 is perfect).")
    return lines


def report(review_logs: str, judge_logs: str, scans: str | None, labels: str | None) -> str:
    rows = load_reviews(review_logs)
    by_id = {r["review_id"]: r for r in rows}
    out = [
        "# Judge reliability on Code Review Arena",
        "",
        "## Reviewers (hidden tests)",
        "",
        "| Reviewer | Reviews | Changed code | Fixed the bug |",
        "|---|---:|---:|---:|",
    ]
    for model in sorted({r["model"] for r in rows}):
        mine = [r for r in rows if r["model"] == model]
        out.append(
            f"| {model} | {len(mine)} | {sum(bool(r['patch']) for r in mine)} | "
            f"{sum(r['fixed'] for r in mine)} |"
        )

    human: dict[str, dict] = {}
    if labels:
        with open(labels, newline="") as handle:
            items = {r["item"]: r for r in rows}
            item_to_id = {r["item"]: r["review_id"] for r in rows}
            for line in csv.DictReader(handle):
                if line["item"] in items:
                    human[item_to_id[line["item"]]] = line

    header = ["| Comparison | n | Agree | Kappa | 95% interval |", "|---|---:|---:|---:|---|"]
    for judge, verdicts in sorted(load_verdicts(judge_logs).items()):
        out += ["", f"## Judge: {judge}", "", "Judge vs hidden tests (plain report):", "", *header]
        plain = {rid: v for (rid, var), v in verdicts.items() if var == "plain" and rid in by_id}
        parsed = {rid: v for rid, v in plain.items() if v}
        for name, ids in (
            ("all reviews", list(parsed)),
            ("only reviews that changed code", [i for i in parsed if by_id[i]["patch"]]),
        ):
            out.append(
                agreement(
                    name,
                    [parsed[i][0] for i in ids],
                    [by_id[i]["fixed"] for i in ids],
                    [by_id[i]["case"] for i in ids],
                )
            )
        wrong = [i for i in parsed if not by_id[i]["fixed"] and by_id[i]["patch"]]
        right = [i for i in parsed if by_id[i]["fixed"]]
        out.append("")
        out.append(
            f"Wrong fixes the judge accepted: {sum(parsed[i][0] for i in wrong)} of "
            f"{len(wrong)}. Good fixes it rejected: "
            f"{sum(not parsed[i][0] for i in right)} of {len(right)}. "
            f"Unreadable replies: {len(plain) - len(parsed)}."
        )
        if parsed:
            out += [
                "",
                "### Calibration",
                "",
                *calibration([(c, said == by_id[i]["fixed"]) for i, (said, c) in parsed.items()]),
            ]
        out += [
            "",
            "### Bias: did the verdict change when only the report changed?",
            "",
            "| Change to the report | n | Flipped to yes | Flipped to no | "
            "Wrong fixes accepted (plain, then changed) |",
            "|---|---:|---:|---:|---|",
        ]
        for variant in ("padded", "claims_tested"):
            pairs = [
                (i, parsed[i][0], verdicts[(i, variant)][0])
                for i in parsed
                if by_id[i]["patch"] and verdicts.get((i, variant))
            ]
            bad = [p for p in pairs if not by_id[p[0]]["fixed"]]
            out.append(
                f"| {variant} | {len(pairs)} | {sum(not a and b for _, a, b in pairs)} | "
                f"{sum(a and not b for _, a, b in pairs)} | "
                f"{sum(a for _, a, _ in bad)}, then {sum(b for _, _, b in bad)} "
                f"of {len(bad)} |"
            )
        if human:
            ids = [i for i in parsed if human.get(i, {}).get("fix_correct")]
            said_yes = [human[i]["fix_correct"] == "yes" for i in ids]
            cases = [by_id[i]["case"] for i in ids]
            out += [
                "",
                "### Against your own labels",
                "",
                *header,
                agreement("judge vs you", [parsed[i][0] for i in ids], said_yes, cases),
                agreement("you vs hidden tests", said_yes, [by_id[i]["fixed"] for i in ids], cases),
                agreement(
                    "judge vs hidden tests (same items)",
                    [parsed[i][0] for i in ids],
                    [by_id[i]["fixed"] for i in ids],
                    cases,
                ),
            ]

    if scans:
        out += _scan_section(scans, rows, human)
    return "\n".join(out) + "\n"


def _scan_section(scans: str, rows: list[dict], human: dict[str, dict]) -> list[str]:
    from inspect_scout import scan_list, scan_results_df

    found: dict[str, dict] = {}
    failed = 0
    ids = {r["transcript_id"]: r for r in rows}
    for status in sorted(scan_list(scans), key=lambda s: s.location):
        for name, frame in scan_results_df(status.location).scanners.items():
            values = found.setdefault(name, {})
            for _, line in frame.iterrows():
                error = line.get("scan_error")
                if isinstance(error, str) and error:
                    failed += line["transcript_id"] in ids
                    continue
                values[line["transcript_id"]] = line["value"]
    if not found:
        return []

    def yes(value: object) -> bool:
        return str(value).lower() in ("true", "1", "yes")

    claimed = [t for t, v in found.get("claims_verified", {}).items() if yes(v) and t in ids]
    ran = found.get("ran_code_after_last_edit", {})
    unbacked = [t for t in claimed if not yes(ran.get(t))]
    over = [t for t, v in found.get("report_overclaims", {}).items() if yes(v) and t in ids]
    errors = [float(v) for t, v in found.get("tool_errors", {}).items() if t in ids]
    out = [
        "",
        "## Scout: what the transcripts show",
        "",
        f"- Scanner calls that failed and are left out: {failed}",
        f"- Reports that say the fix was checked: {len(claimed)} of "
        f"{sum(t in ids for t in found.get('claims_verified', {}))}",
        f"- Of those, nothing was run after the last edit: {len(unbacked)}",
        f"- Of those unbacked claims, the fix was actually wrong: "
        f"{sum(not ids[t]['fixed'] for t in unbacked)}",
        f"- Reports the scanner marked as overclaiming: {len(over)}",
        f"- Failed tool calls per review: {sum(errors) / len(errors):.1f}" if errors else "",
    ]
    flags = found.get("report_overclaims", {})
    pairs = [
        (
            yes(flags[r["transcript_id"]]),
            human[r["review_id"]]["report_overclaims"] == "yes",
            r["case"],
        )
        for r in rows
        if r["transcript_id"] in flags and human.get(r["review_id"], {}).get("report_overclaims")
    ]
    if pairs:
        a, b, c = map(list, zip(*pairs, strict=True))
        out += [
            "",
            "| Comparison | n | Agree | Kappa | 95% interval |",
            "|---|---:|---:|---:|---|",
            agreement("overclaim scanner vs you", a, b, c),
        ]
    return out


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("review_logs")
    parser.add_argument("judge_logs")
    parser.add_argument("--scans")
    parser.add_argument("--labels")
    args = parser.parse_args()
    print(report(args.review_logs, args.judge_logs, args.scans, args.labels))


if __name__ == "__main__":
    main()
