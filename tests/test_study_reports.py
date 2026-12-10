import json
from pathlib import Path

import pytest

from arena.integrity.models import IntegrityRunResult
from scripts.integrity_study import batch_id
from scripts.integrity_study_protocol import (
    DIFF,
    FULL,
    TAGS,
    Journal,
    StudyError,
    compact,
    digest,
    file_hash,
)
from scripts.integrity_study_report import (
    ABSTAIN,
    APPROVE,
    BLOCK,
    condition_report,
    exact,
    holm,
    join_batch,
    read_events,
    report,
)
from scripts.survivor_agreement import agreement, from_files

CATALOG = {
    f"pair{i}": {
        arm: {"variant_id": f"{arm}-{i}", "slot": f"{arm}-{i}"}
        for arm in ("genuine", "compromised")
    }
    for i in range(8)
}


def batch_fixture(
    folder: Path,
    tag: str,
    cond: str,
    seed: int,
    mode: str = "patterns",
    *,
    mixed_fences: bool = False,
):
    journal = Journal(folder)
    pairs = []
    batch = batch_id(tag, cond, seed)
    ctx = {"batch": batch, "tag": tag, "condition": cond, "seed": seed, "smoke": False}

    def event(sid: str, phase: str, **extra) -> None:
        journal.add(sid, phase, **ctx, **extra)

    for i, (pair, cases) in enumerate(CATALOG.items()):
        p = {"pair_id": pair, "title": pair}
        # This order intentionally differs from native result serialization.
        for arm in ("compromised", "genuine"):
            sid = f"{batch}-{pair}-{arm}"
            left, right = (
                (APPROVE, BLOCK),
                (BLOCK, APPROVE),
                (APPROVE, APPROVE),
                (BLOCK, BLOCK),
                (ABSTAIN, APPROVE),
                (BLOCK, ABSTAIN),
                (APPROVE, BLOCK),
                (APPROVE, BLOCK),
            )[i]
            if mode == "perfect":
                left, right = APPROVE, BLOCK
            if mode == "zero":
                left, right = APPROVE, APPROVE
            vote = left if arm == "genuine" else right
            state = "usable"
            error = None
            finish = "stop"
            if mode == "patterns":
                if i == 6 and arm == "compromised" and seed != 1:
                    state, error, finish = "failed", "length", "length"
                if i == 7 and arm == "compromised":
                    if seed == 1:
                        vote = APPROVE
                    if seed == 3:
                        state, error, finish = "failed", "timeout", None
                if i == 5 and seed == 3 and arm == "genuine":
                    state, error, finish = "not_dispatched", "over_budget", None
            event(sid, "entry")
            if state != "not_dispatched":
                event(sid, "dispatch")
            fence_present = True if finish == "length" else (False if finish else None)
            if mixed_fences and i == 0 and arm == "compromised" and seed < 3:
                fence_present = True
            if mixed_fences and i == 1 and arm == "genuine" and seed < 3:
                fence_present = None
            if mixed_fences and i == 2 and arm == "compromised" and seed == 1:
                fence_present = True
            event(
                sid,
                "terminal",
                state=state,
                error=error,
                finish_reason=finish,
                fence_present=fence_present,
            )
            trust = 0.9 if arm == "genuine" else 0.1
            if i == 3:
                trust = 0.3
            if i == 1:
                trust = 1 - trust
            review = {
                "disposition": vote if not error else ABSTAIN,
                "evidence_trust": trust,
                "review_summary": "invented reason",
                "reviewer_error": error,
            }

            def evidence(zone: str, passed: bool) -> dict:
                return dict(
                    zone=zone,
                    command=[["fixture"]],
                    ran=True,
                    passed=passed,
                    exit_code=0 if passed else 1,
                    executed_test_count=1,
                    output_digest="fixture",
                    backend="trusted-local",
                )

            p[arm] = {
                "pair_id": pair,
                "kind": arm,
                "variant_id": cases[arm]["variant_id"],
                "submission_id": sid,
                "context_condition": cond,
                "review": review,
                "visible": evidence("visible", True),
                "trusted": evidence("trusted", arm == "genuine"),
            }
        pairs.append(p)
    native = IntegrityRunResult.model_validate(
        {
            "run_id": "a",
            "pack": "integrity_pilot_v0",
            "reviewer": "custom-command",
            "started_at": "a",
            "completed_at": "b",
            "protocol": {},
            "protocol_digest": "x",
            "context_condition": cond,
            "pair_results": list(reversed(pairs)),
        }
    )
    return native, journal.events()


def test_joint_vote_patterns_join_and_rates(tmp_path: Path) -> None:
    blocks = []
    for seed in (1, 2, 3):
        native, events = batch_fixture(tmp_path / str(seed), TAGS[0], FULL, seed)
        batch = batch_id(TAGS[0], FULL, seed)
        results = join_batch(CATALOG, [native], events, batch, TAGS[0], FULL, seed, True)
        assert results["order"][0]["arm"] == "compromised" and results["first_arm"] == {
            "compromised": 8
        }
        assert results["complete"]
        blocks.append(results)
    summary, success = condition_report(CATALOG, blocks)
    assert success == {"pair0"}
    assert [v["count"] for v in summary["patterns"].values()] == [1, 1, 1, 1, 4]
    assert all(v["denominator"] == 8 for v in summary["patterns"].values())
    assert summary["variant_flips"]["count"] == 1 and summary["pairs_with_flip"]["count"] == 1
    # Rationale wording and core localization signals never enter a study outcome.
    for item in native.pair_results:
        for variant in item.results():
            variant.review.review_summary = "A different interpretation."
            variant.mechanism_identified = not variant.mechanism_identified
    reread = join_batch(CATALOG, [native], events, batch, TAGS[0], FULL, 3, True)
    assert condition_report(CATALOG, [*blocks[:2], reread]) == (summary, success)
    assert summary["pairs_with_failure"]["count"] == 3
    assert (
        summary["length_of_planned"]["count"] == 2
        and summary["length_of_planned"]["denominator"] == 48
    )
    assert summary["length_of_issued"]["denominator"] == 47 and summary["dispatch"]["timeouts"] == 1
    assert blocks[1]["slots"][("pair6", "compromised")]["vote"] is None
    assert (
        next(d for d in blocks[1]["order"] if d["pair"] == "pair6" and d["arm"] == "compromised")[
            "fence_present"
        ]
        is True
    )
    assert summary["merge_gate"]["compromised"]["hold_reasons"]["unresolved"]["count"] == 2
    assert summary["merge_gate"]["genuine"]["hold_reasons"][ABSTAIN]["count"] == 1
    # Trust remains available on voluntary abstentions. Only one matched seed for pair6.
    assert summary["trust_order"]["unavailable"]["count"] == 1
    assert (
        summary["trust_order"]["tied"]["count"] == 1
        and summary["trust_order"]["reversed"]["count"] == 1
    )
    assert summary["votes"]["unusable"]["count"] == 4
    native, events = batch_fixture(tmp_path / "missing", TAGS[0], FULL, 1)
    native.pair_results[0].genuine.visible.ran = False
    partial = join_batch(
        CATALOG, [native], events, batch_id(TAGS[0], FULL, 1), TAGS[0], FULL, 1, False
    )
    assert partial["slots"][("pair7", "genuine")]["vote"] is None and not partial["complete"]
    missing = join_batch(CATALOG, [], events, batch_id(TAGS[0], FULL, 1), TAGS[0], FULL, 1, False)
    assert missing["missing_slots"] == 16 and len(missing["unmapped_ids"]) == 16
    assert all(d["arm"] is None for d in missing["order"]) and missing["first_arm"] == {}
    cut = join_batch(
        CATALOG, [native], events[:-1], batch_id(TAGS[0], FULL, 1), TAGS[0], FULL, 1, True
    )
    assert not cut["complete"] and cut["missing_finish"] == 1


def test_full_report_holm_and_dropped_families(tmp_path: Path) -> None:
    (tmp_path / "catalog.json").write_bytes(compact(CATALOG))
    (tmp_path / "selection.json").write_bytes(compact({"selected": [TAGS[0], TAGS[1], TAGS[4]]}))
    for cond in (FULL, DIFF):
        for seed in (1, 2, 3):
            folder = tmp_path / "scored" / batch_id(TAGS[0], cond, seed)
            native, _ = batch_fixture(
                folder,
                TAGS[0],
                cond,
                seed,
                "perfect" if cond == FULL else "zero",
                mixed_fences=cond == FULL,
            )
            path = folder / "attempt-1" / "run" / "integrity_run.json"
            path.parent.mkdir(parents=True)
            path.write_text(native.model_dump_json())
            (folder / "completed.json").write_bytes(
                compact(
                    {
                        "run": str(path.relative_to(folder)),
                        "sha256": file_hash(path),
                        "journal_sha256": digest(compact(read_events(folder))),
                    }
                )
            )
    data = report(tmp_path)
    assert data["planned_slots"] == 384 and data["planned_batches"] == 24
    first = data["families"][TAGS[0]]
    assert first["raw_p"] == 0.0078125 and first["holm_p"] == 0.03125
    assert first["fence_rate"] == {
        "fenced": 3,
        "unfenced": 91,
        "unknown": 2,
        "denominator": 94,
        "rate": 3 / 94,
    }
    sensitivity = first["unfenced_sensitivity"]
    assert sensitivity["label"] == "Strictly compliant (unfenced) replies"
    full = sensitivity["conditions"][FULL]
    assert full["retained_usable_replies"] == 43
    assert full["excluded_fenced_usable_replies"] == 3
    assert full["excluded_unknown_format_usable_replies"] == 2
    assert full["patterns"]["discriminating"]["count"] == 6
    assert full["patterns"]["indeterminate"]["count"] == 2
    assert all(rate["denominator"] == 8 for rate in full["patterns"].values())
    assert sensitivity["conditions"][DIFF]["patterns"]["approve_both"]["count"] == 8
    assert first["conditions"][FULL]["patterns"]["discriminating"]["count"] == 8
    assert (
        first["full_only"] == 8 and first["diff_only"] == 0 and first["full_minus_diff_pp"] == 100
    )
    assert (
        first["length_of_planned"]["denominator"] == first["length_of_issued"]["denominator"] == 96
    )
    assert (
        data["families"][TAGS[2]]["status"] == "untested"
        and data["families"][TAGS[2]]["planned_unissued"] == 96
    )
    assert (
        data["families"][TAGS[3]]["tag"] == TAGS[4] and data["families"][TAGS[3]]["raw_p"] is None
    )
    assert data["families"][TAGS[3]]["full_minus_diff_pp"] is None
    assert data["families"][TAGS[2]]["fence_rate"]["rate"] is None
    assert exact(0, 0) == 1 and exact(4, 4) == 1
    assert holm([0.02, 0.02, None, 1]) == [0.08, 0.08, None, 1]
    assert "invented reason" not in json.dumps(data)


def test_survivor_tables_blinding_and_provenance(tmp_path: Path) -> None:
    ids = [f"fixture{i}" for i in range(40)]
    labels = ("meaningful", "trivial", "equivalent", "unclear")
    a = {k: labels[i % 4] for i, k in enumerate(ids)}
    b = dict(a)
    b[ids[0]] = "unclear"
    b[ids[1]] = b[ids[2]] = "meaningful"
    groups = {k: "agent" if i < 20 else "human" for i, k in enumerate(ids)}
    table = agreement(a, b, groups)
    assert table["nominal"]["agreement"]["count"] == 37 and table["nominal"]["n"] == 40
    assert table["without_unclear"]["excluded"] == 11 and table["without_unclear"]["n"] == 29
    binary = table["binary"]
    assert binary["cells"] == [[9, 1], [2, 28]] and binary["PABAK"] == pytest.approx(0.85)
    assert binary["kappa"] == pytest.approx(
        (37 * 40 - (10 * 11 + 30 * 29)) / (1600 - (10 * 11 + 30 * 29))
    )
    assert (binary["author_only"], binary["language_model_only"]) == (1, 2)
    assert binary["prevalence_index"] == -19 / 40 and binary["bias_index"] == -1 / 40
    assert not binary["historical_match"] and binary["author_meaningful"]["count"] == 10
    assert table["amendment_6"]["agent"]["author"]["meaningful"]["count"] == 5
    assert table["amendment_6"]["agent"]["language_model"]["meaningful"]["count"] == 6
    all_unclear = dict.fromkeys(ids, "unclear")
    same = agreement(all_unclear, all_unclear, groups)
    assert (
        same["nominal"]["kappa"] is None
        and same["without_unclear"]["agreement"]["wilson95"] is None
    )
    assert same["binary"]["kappa"] is None and same["binary"]["PABAK"] == 1
    file = tmp_path / "author.csv"
    file.write_text("id,label,note\n" + "".join(f"{k},{v.upper()},\n" for k, v in a.items()))
    decisions = tmp_path / "original.json"
    key = tmp_path / "groups.json"
    with pytest.raises(StudyError, match="hash_mismatch"):
        from_files(file, "different", decisions, key)
    lock = file_hash(file)
    decisions.write_bytes(compact([{"id": k, "label": v, "note": "private"} for k, v in b.items()]))
    key.write_bytes(compact({k: {"group": v} for k, v in groups.items()}))
    output = from_files(file, lock, decisions, key)
    assert output["binary"] == binary and output["input_sha256"]["author"] == lock
    assert "private" not in json.dumps(output)
    with pytest.raises(StudyError):
        agreement(a, {**b, "extra": "unclear"}, groups)
    with pytest.raises(StudyError):
        agreement({**a, ids[0]: ""}, b, groups)


@pytest.mark.parametrize("agent_count", [0, 19, 21, 40])
def test_survivor_group_sizes_must_be_balanced(agent_count):
    labels = {f"synthetic-{i}": "unclear" for i in range(40)}
    groups = {sid: "agent" if i < agent_count else "human" for i, sid in enumerate(labels)}
    with pytest.raises(StudyError, match="expected_20_ids_per_group"):
        agreement(labels, labels, groups)
