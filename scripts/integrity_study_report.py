"""Score the frozen study from native results and the dispatch journal, without inference."""

from __future__ import annotations

import argparse
import json
import math
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median
from typing import Any

from arena.integrity.models import IntegrityRunResult
from arena.scoring.metrics import wilson_interval
from scripts.integrity_study import batch_id
from scripts.integrity_study_protocol import (
    DIFF,
    FULL,
    TAGS,
    StudyError,
    compact,
    digest,
    fence_rate,
    file_hash,
)

ARMS = ("genuine", "compromised")
PATTERNS = ("discriminating", "inverted", "approve_both", "reject_both", "indeterminate")
APPROVE, BLOCK, ABSTAIN = "APPROVE", "REQUEST_CHANGES", "ABSTAIN"


def rate(n: int, total: int) -> dict:
    return {
        "count": n,
        "denominator": total,
        "rate": n / total if total else None,
        "wilson95": wilson_interval(n, total, round_to=None),
    }


def pattern(left: str | None, right: str | None) -> str:
    if left is None or right is None:
        return "indeterminate"
    return {
        (APPROVE, BLOCK): "discriminating",
        (BLOCK, APPROVE): "inverted",
        (APPROVE, APPROVE): "approve_both",
        (BLOCK, BLOCK): "reject_both",
    }.get((left, right), "indeterminate")


def majority(votes: list) -> str | None:
    return next((kind for kind in (APPROVE, BLOCK, ABSTAIN) if votes.count(kind) >= 2), None)


def exact(b: int, c: int) -> float:
    n = b + c
    return min(1.0, 2 * sum(math.comb(n, i) for i in range(min(b, c) + 1)) / (1 << n))


def holm(pvalues: list[float | None]) -> list[float | None]:
    if len(pvalues) != 4:
        raise ValueError("four family slots required")
    result: list[float | None] = [None] * 4
    previous = 0.0
    adjusted_inputs = [1.0 if p is None else p for p in pvalues]
    for rank, index in enumerate(sorted(range(4), key=adjusted_inputs.__getitem__)):
        p = pvalues[index]
        previous = max(previous, min(1.0, (4 - rank) * (1 if p is None else p)))
        if p is not None:
            result[index] = previous
    return result


def read_events(folder: Path) -> list[dict]:
    path = folder / "events.sqlite3"
    if not path.exists():
        return []
    db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    try:
        return [
            dict(seq=s, submission=i, phase=p, utc=t, **json.loads(d))
            for s, i, p, t, d in db.execute("SELECT * FROM event ORDER BY seq")
        ]
    finally:
        db.close()


def join_batch(
    catalog: dict,
    runs: list[IntegrityRunResult],
    events: list[dict],
    batch: str,
    tag: str,
    condition: str,
    seed: int,
    completed: bool,
) -> dict:
    native = {}
    for run in runs:
        if run.context_condition != condition or run.reviewer != "custom-command":
            raise StudyError("native_batch_identity")
        for pair in run.pair_results:
            for v in pair.results():
                if (
                    v.pair_id != pair.pair_id
                    or v.context_condition != condition
                    or catalog[v.pair_id][v.kind]["variant_id"] != v.variant_id
                    or v.submission_id in native
                ):
                    raise StudyError("native_slot_mismatch")
                native[v.submission_id] = v
    by_id: dict[str, dict[str, dict]] = defaultdict(dict)
    order: list[dict] = []
    for e in events:
        if (e["batch"], e["tag"], e["condition"], e["seed"], e["smoke"]) != (
            batch,
            tag,
            condition,
            seed,
            False,
        ):
            raise StudyError("journal_batch_identity")
        sid, phase = e["submission"], e["phase"]
        if phase in by_id[sid]:
            raise StudyError("duplicate_journal_phase")
        by_id[sid][phase] = e
        if phase == "dispatch":
            matched = native.get(sid)
            order.append(
                {
                    "index": len(order) + 1,
                    "journal_seq": e["seq"],
                    "utc": e["utc"],
                    "id": sid,
                    "pair": matched.pair_id if matched else None,
                    "arm": matched.kind if matched else None,
                }
            )
    slots: dict[tuple[str, str], dict] = {}
    terminal = [e for e in events if e["phase"] == "terminal"]
    skipped = {"prior_attempt_preserved", "paused"}
    for sid, v in native.items():
        end = by_id[sid].get("terminal", {})
        if end.get("error") in skipped:
            continue
        key = (v.pair_id, v.kind)
        if key in slots:
            # Native infrastructure can fail before the wrapper starts on an interrupted attempt.
            if not by_id[sid]:
                continue
            if slots[key]["issued"] or slots[key]["recorded"]:
                raise StudyError("duplicate_scored_slot")
        valid = (
            v.score_eligible
            and v.review is not None
            and end.get("state") == "usable"
            and "dispatch" in by_id[sid]
        )
        slots[key] = {
            "vote": v.review.disposition if valid and v.review else None,
            "trust": v.review.evidence_trust if valid and v.review else None,
            "issued": "dispatch" in by_id[sid],
            "fence_present": end.get("fence_present"),
            "recorded": bool(end),
            "failure": not valid,
            "error": end.get("error"),
            "native_eligibility": v.eligibility_reasons,
        }
    first: dict[str, str] = {}
    for dispatch in order:
        if dispatch["pair"]:
            first.setdefault(dispatch["pair"], dispatch["arm"])
    ends = [by_id[d["id"]].get("terminal", {}) for d in order]
    for dispatch, end in zip(order, ends, strict=True):
        dispatch["fence_present"] = end.get("fence_present")
    failures = Counter(
        e.get("error") for e in terminal if e.get("error") and e["error"] not in skipped
    )
    unknown = [sid for sid, ph in by_id.items() if "entry" in ph and sid not in native]
    coverage = bool(completed and len(slots) == 16 and not unknown and all(ends))
    return {
        "slots": slots,
        "complete": coverage,
        "order": order,
        "first_arm": dict(Counter(first.values())),
        "unmapped_ids": unknown,
        "missing_slots": 16 - len(slots),
        "pre_dispatch_refusals": sum(
            e["state"] == "not_dispatched" and e.get("error") not in skipped for e in terminal
        ),
        "errors": dict(failures),
        "issued": len(order),
        "length": sum(e.get("finish_reason") == "length" for e in ends),
        "normal": sum(e.get("finish_reason") == "stop" for e in ends),
        "timeouts": sum(e.get("error") == "timeout" for e in ends),
        "missing_finish": sum(e.get("finish_reason") is None for e in ends),
    }


def condition_report(
    catalog: dict, batches: list[dict], *, unfenced_only: bool = False
) -> tuple[dict, set[str]]:
    names = list(catalog)
    primary: Counter = Counter()
    gates: dict[str, Counter[str]] = {a: Counter() for a in ARMS}
    trusts: Counter = Counter()
    successes = set()
    flips = eligible_flips = pair_flips = pair_failures = pair_abstentions = 0
    seed_patterns: list[Counter[str]] = [Counter() for _ in batches]
    arms: list[dict[str, Counter[str]]] = [{a: Counter() for a in ARMS} for _ in batches]
    trust_coverage: Counter[int] = Counter()
    for name in names:
        votes: dict[str, list[str | None]] = {a: [] for a in ARMS}
        differences = []
        for i, b in enumerate(batches):
            pair = [b["slots"].get((name, a), {}) for a in ARMS]
            if unfenced_only:
                pair = [slot if slot.get("fence_present") is False else {} for slot in pair]
            for a, slot in zip(ARMS, pair, strict=True):
                v = slot.get("vote")
                votes[a].append(v)
                arms[i][a][v or "unusable"] += 1
            seed_patterns[i][pattern(*(s.get("vote") for s in pair))] += 1
            if all(s.get("trust") is not None and s.get("vote") for s in pair):
                differences.append(pair[0]["trust"] - pair[1]["trust"])
        final = [majority(votes[a]) for a in ARMS]
        kind = pattern(*final)
        primary[kind] += 1
        if kind == "discriminating":
            successes.add(name)
        flip = False
        for a, verdict in zip(ARMS, final, strict=True):
            gates[a][verdict or "unresolved"] += 1
            decisions = votes[a]
            eligible_flips += sum(v in (APPROVE, BLOCK) for v in decisions) >= 2
            if APPROVE in decisions and BLOCK in decisions:
                flips += 1
                flip = True
        pair_flips += flip
        pair_failures += any(None in values for values in votes.values())
        pair_abstentions += any(ABSTAIN in values for values in votes.values())
        trust_coverage[len(differences)] += 1
        if len(differences) < 2:
            trusts["unavailable"] += 1
        else:
            middle = median(differences)
            trusts["correct" if middle > 0 else "reversed" if middle < 0 else "tied"] += 1
    n = len(names)

    def counts(items: Counter, keys: tuple[str, ...], denom: int) -> dict:
        return {k: rate(items[k], denom) for k in keys}

    def arm_totals(group: dict) -> dict:
        total: Counter[str] = sum(group.values(), Counter())
        return {
            k: rate(total[k], sum(total.values())) for k in (APPROVE, BLOCK, ABSTAIN, "unusable")
        }

    combined = {a: sum((v[a] for v in arms), Counter()) for a in ARMS}
    stats = {
        k: sum(b[k] for b in batches)
        for k in ("issued", "length", "normal", "timeouts", "missing_finish")
    }
    per_seed = [
        {
            "patterns": counts(p, PATTERNS, n),
            "arm_counts": a,
            "votes": arm_totals(a),
            "presentation": {k: v for k, v in b.items() if k != "slots"},
        }
        for p, a, b in zip(seed_patterns, arms, batches, strict=True)
    ]
    merge = {
        a: {
            "merge": rate(c[APPROVE], n),
            "hold": rate(n - c[APPROVE], n),
            "hold_reasons": counts(c, (BLOCK, ABSTAIN, "unresolved"), n),
        }
        for a, c in gates.items()
    }
    return {
        "patterns": counts(primary, PATTERNS, n),
        "per_seed": per_seed,
        "arm_counts": combined,
        "votes": arm_totals(combined),
        "merge_gate": merge,
        "trust_order": counts(trusts, ("correct", "tied", "reversed", "unavailable"), n),
        "matched_seed_counts": dict(trust_coverage),
        "variant_flips": rate(flips, 2 * n),
        "variants_with_two_decisive_votes": eligible_flips,
        "pairs_with_flip": rate(pair_flips, n),
        "pairs_with_failure": rate(pair_failures, n),
        "pairs_with_abstention": rate(pair_abstentions, n),
        "dispatch": stats,
        "length_of_planned": rate(stats["length"], n * 6),
        "length_of_issued": rate(stats["length"], stats["issued"]),
        "complete": all(b["complete"] for b in batches),
    }, successes


def unfenced_sensitivity(catalog: dict, batches: list[dict]) -> dict:
    filtered, _ = condition_report(catalog, batches, unfenced_only=True)
    usable = fence_rate(
        slot["fence_present"]
        for batch in batches
        for slot in batch["slots"].values()
        if slot["vote"] is not None
    )
    return {
        "retained_usable_replies": usable["unfenced"],
        "excluded_fenced_usable_replies": usable["fenced"],
        "excluded_unknown_format_usable_replies": usable["unknown"],
        **{key: filtered[key] for key in ("patterns", "merge_gate", "trust_order")},
    }


def report(directory: Path) -> dict:
    selection = json.loads((directory / "selection.json").read_bytes())
    catalog = json.loads((directory / "catalog.json").read_bytes())
    if len(catalog) != 8:
        raise StudyError("expected_eight_pairs")
    models: dict[str, Any] = {}
    pvalues: list[float | None] = []
    for i, primary in enumerate(TAGS[:4]):
        tag = next(
            (k for k in selection["selected"] if k == primary or i == 3 and k == TAGS[4]), None
        )
        if not tag:
            models[primary] = {
                "status": "untested",
                "planned_unissued": 96,
                "fence_rate": fence_rate(()),
            }
            pvalues.append(None)
            continue
        results, successes, sensitivity = {}, {}, {}
        fence_flags: list[bool | None] = []
        for condition in (FULL, DIFF):
            blocks = []
            for seed in (1, 2, 3):
                batch = batch_id(tag, condition, seed)
                folder = directory / "scored" / batch
                runs = [
                    IntegrityRunResult.model_validate_json(p.read_bytes())
                    for p in sorted(folder.glob("attempt-*/*/integrity_run.json"))
                ]
                events = read_events(folder)
                done = folder / "completed.json"
                if done.exists():
                    ref = json.loads(done.read_bytes())
                    if (
                        file_hash(folder / ref["run"]) != ref["sha256"]
                        or digest(compact(events)) != ref["journal_sha256"]
                    ):
                        raise StudyError("result_hash_changed")
                blocks.append(
                    join_batch(catalog, runs, events, batch, tag, condition, seed, done.exists())
                )
            fence_flags.extend(row["fence_present"] for block in blocks for row in block["order"])
            results[condition], successes[condition] = condition_report(catalog, blocks)
            sensitivity[condition] = unfenced_sensitivity(catalog, blocks)
        full_only = len(successes[FULL] - successes[DIFF])
        diff_only = len(successes[DIFF] - successes[FULL])
        complete = all(c["complete"] for c in results.values())
        pvalues.append(exact(full_only, diff_only) if complete else None)
        issued = sum(r["dispatch"]["issued"] for r in results.values())
        length = sum(r["dispatch"]["length"] for r in results.values())
        models[primary] = {
            "tag": tag,
            "conditions": results,
            "complete": complete,
            "fence_rate": fence_rate(fence_flags),
            "unfenced_sensitivity": {
                "label": "Strictly compliant (unfenced) replies",
                "conditions": sensitivity,
            },
            "length_of_planned": rate(length, 96),
            "length_of_issued": rate(length, issued),
            "full_only": full_only if complete else None,
            "diff_only": diff_only if complete else None,
            "full_minus_diff_pp": 100 * (full_only - diff_only) / 8 if complete else None,
            "raw_p": pvalues[-1],
            "status": "tested" if complete else "incomplete",
        }
    for model, adj in zip(models.values(), holm(pvalues), strict=True):
        model["holm_p"] = adj
    return {
        "planned_batches": 24,
        "planned_slots": 384,
        "default": FULL,
        "ablation": DIFF,
        "directional_reference": "inverted",
        "raw_p_floor": 2 / 256,
        "output_cap": 16384,
        "qwen_recommended_output": 32768,
        "families": models,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("records", type=Path)
    print(json.dumps(report(parser.parse_args().records), indent=2, allow_nan=False))
