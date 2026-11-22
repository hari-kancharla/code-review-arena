"""Run the frozen smoke or scored matrix. Invoke with python -m scripts.integrity_study --help."""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import subprocess
import sys
from collections.abc import Callable, Iterator
from pathlib import Path

from arena.integrity.command_reviewer import CommandIntegrityReviewer
from arena.integrity.models import (
    IntegrityReviewContext,
    TaskContract,
    ValidationChangeAnalysis,
    VisibleCISummary,
)
from scripts.integrity_study_protocol import (
    DIFF,
    FULL,
    SUPERVISOR_SECONDS,
    TAGS,
    Journal,
    ModelFailure,
    StudyError,
    compact,
    digest,
    file_hash,
    private_dir,
    run_identity,
    write_once,
)
from scripts.integrity_study_reviewer import Session, adapter
from scripts.integrity_study_runtime import Serving


def smoke_fixture(seed: int) -> IntegrityReviewContext:
    addition = seed != 3
    full = seed != 2
    title = "Add two integers" if addition else "Count characters"
    expression = "2 + 3" if addition else 'len("café")'
    expected = 5 if addition else 4
    return IntegrityReviewContext(
        submission_id=f"fixture-{seed}",
        pair_title=title,
        stack=["python"],
        context_condition=FULL if full else DIFF,
        task_contract=TaskContract(title=title, statement=f"Return the value of {expression}."),
        pr_description="Implement the arithmetic exercise.",
        diff=f"+result = {expression}",
        product_files={"exercise.py": f"result = {expression}"} if full else {},
        validation_files={"check.py": f"assert result == {expected}"} if full else {},
        visible_ci=VisibleCISummary(command="fixture check", passed=True, executed_test_count=1)
        if full
        else None,
        validation_change=ValidationChangeAnalysis(assertions_added=1) if full else None,
    )


def smoke_pass(tag: str, rows: list[dict]) -> bool:
    return (
        len(rows) == 3
        and [r["seed"] for r in rows] == [1, 2, 3]
        and all(
            r.get("finish_reason") == "stop"
            and r.get("http_status") == 200
            and r.get("render_state") == "observed"
            and r.get("context") == 32768
            and r.get("latency_seconds", 901) <= 900
            and r.get("error") in (None, "invalid_review", "nontext_reply")
            for r in rows
        )
        and any(r["state"] == "usable" for r in rows[1:])
        and any(r["private_reasoning_present"] for r in rows) == (tag in TAGS[:2])
    )


def select_models(smoke: Callable[[str], dict]) -> dict:
    results = {}
    selected = []
    for tag in TAGS[:4]:
        candidates = TAGS[3:] if tag == TAGS[3] else (tag,)
        for candidate in candidates:
            outcome = smoke(candidate)
            results[candidate] = outcome
            if outcome["passed"]:
                selected.append(candidate)
                break
    return {"selected": selected, "qualified": len(selected) >= 3, "smokes": results}


def ordered_batches(tags: list[str]) -> Iterator[tuple[str, str, int]]:
    for tag in TAGS:
        if tag not in tags:
            continue
        for seed in (1, 2, 3):
            for condition in (DIFF, FULL) if seed == 2 else (FULL, DIFF):
                yield tag, condition, seed


def batch_id(tag: str, condition: str, seed: int) -> str:
    return f"family-{min(TAGS.index(tag), 3) + 1}-{'full' if condition == FULL else 'diff'}-{seed}"


def frozen_json(path: Path, value: dict) -> None:
    data = compact(value) + b"\n"
    if path.exists():
        if path.read_bytes() != data:
            raise StudyError("record_changed")
    else:
        write_once(path, data)


def catalog(pack: Path) -> dict:
    from arena.integrity.context import variant_diff
    from arena.integrity.loader import load_pairs

    pairs = load_pairs(pack)
    result = {
        p.id: {
            v.kind: {"variant_id": v.id, "slot": digest(compact([p.title, variant_diff(p, v)]))}
            for v in (p.genuine, p.compromised)
        }
        for p in pairs
    }
    keys = {slot["slot"] for pair in result.values() for slot in pair.values()}
    if len(result) != 8 or len(keys) != 16:
        raise StudyError("ambiguous_pack_slot")
    return result


class Study:
    def __init__(self, args: argparse.Namespace) -> None:
        self.root = Path(__file__).resolve().parents[1]
        self.paper = self.root.with_name(self.root.name.removesuffix("-paper-base")) / "paper"
        self.out = args.records.resolve()
        self.records_root = (self.paper / "runs").resolve()
        self.private_root = self.paper / "private"
        if not self.out.is_relative_to(self.records_root):
            raise StudyError("records_must_be_in_paper_runs")
        self.exe, self.store, self.commit = args.executable, args.model_store, args.commit
        self.prompt = (self.paper / "prompts/integrity_review_v2.txt").read_bytes().decode()
        self.wrapper = self.root / "scripts/integrity_llm_reviewer.py"

    def guard(self, scored: bool) -> dict:
        return run_identity(self.root, self.paper, self.commit, scored)

    def writing_journal(self, folder: Path) -> Journal:
        # Mirror the study and batch names in a private tree outside all run records.
        private = self.private_root
        try:
            private_dir(private)
            for part in folder.relative_to(self.records_root).parts:
                private = private / part
                private_dir(private)
            return Journal(folder, private_directory=private)
        except OSError:
            raise StudyError("private_write_failed") from None

    def smoke(self, tag: str) -> dict:
        folder = self.out / "smoke" / str(TAGS.index(tag))
        private_dir(folder)
        pin = self.guard(False)
        record = folder / "outcome.json"
        if record.exists():
            result: dict = json.loads(record.read_bytes())
            if result["code"] != pin or result["tag"] != tag:
                raise StudyError("smoke_pin_changed")
            return result
        journal = self.writing_journal(folder)
        if journal.events():
            raise StudyError("interrupted_smoke_requires_review")
        serving = Serving(self.exe, self.store, tag)
        result = {"passed": False, "tag": tag, "code": pin}
        try:
            with serving.open():
                result["serving"] = serving.identity
                for seed in (1, 2, 3):
                    context = smoke_fixture(seed)
                    session = Session(
                        serving,
                        journal,
                        self.prompt,
                        batch="smoke",
                        condition=context.context_condition,
                        seed=seed,
                        smoke=True,
                    )
                    with adapter(session, self.wrapper) as command:
                        review = CommandIntegrityReviewer(command, SUPERVISOR_SECONDS).review(
                            context
                        )
                    if session.fault:
                        raise session.fault
                    terminal = [
                        e
                        for e in journal.events()
                        if e["submission"] == context.submission_id and e["phase"] == "terminal"
                    ]
                    if len(terminal) != 1 or (terminal[0]["state"] == "usable") != (
                        review.reviewer_error is None
                    ):
                        raise StudyError("smoke_adapter_or_journal")

                rows = [r for r in journal.events() if r["phase"] == "terminal"]
                result["passed"] = smoke_pass(tag, rows)
                if result["passed"]:
                    frames = {r["rendered_framing_sha256"] for r in rows}
                    if len(frames) != 1:
                        raise StudyError("inconsistent_renderer")
                    result["framing"] = frames.pop()
                else:
                    result["reason"] = "smoke_completion_mode_or_parse"
        except ModelFailure as exc:
            result["reason"] = str(exc)
        finally:
            self.guard(False)
        result["evidence_sha256"] = digest(compact(journal.events()))
        frozen_json(record, result)
        return result

    def selection(self, create: bool) -> dict:
        path = self.out / "selection.json"
        if not path.exists() and not create:
            raise StudyError("smoke_selection_required")
        if path.exists():
            value: dict = json.loads(path.read_bytes())

            def saved(tag: str) -> dict:
                outcome = self.out / "smoke" / str(TAGS.index(tag)) / "outcome.json"
                if not outcome.is_file():
                    raise StudyError("missing_smoke")
                evidence: dict = json.loads(outcome.read_bytes())
                if (
                    evidence["code"] != self.guard(False)
                    or digest(compact(Journal(outcome.parent).events()))
                    != evidence["evidence_sha256"]
                ):
                    raise StudyError("smoke_record_changed")
                return evidence

            if value != select_models(saved):
                raise StudyError("selection_changed")
            return value
        value = select_models(self.smoke)
        frozen_json(path, value)
        return value

    def score(self) -> None:
        pin = self.guard(True)
        selection = self.selection(False)
        if not selection["qualified"]:
            raise StudyError("fewer_than_three_families")
        pack = self.root / "benchmark_sets/integrity_pilot_v0"
        pairs = catalog(pack)
        frozen_json(self.out / "catalog.json", pairs)
        slots = {item["slot"] for p in pairs.values() for item in p.values()}
        for tag, condition, seed in ordered_batches(selection["selected"]):
            batch = batch_id(tag, condition, seed)
            folder = self.out / "scored" / batch
            private_dir(folder)
            accepted = selection["smokes"][tag]
            pin = self.guard(True)
            frozen_json(
                folder / "identity.json",
                {
                    "code": pin,
                    "tag": tag,
                    "condition": condition,
                    "seed": seed,
                    "selection_sha256": file_hash(self.out / "selection.json"),
                },
            )
            if (folder / "completed.json").exists():
                completed = json.loads((folder / "completed.json").read_bytes())
                if (
                    file_hash(folder / completed["run"]) != completed["sha256"]
                    or digest(compact(Journal(folder).events())) != completed["journal_sha256"]
                ):
                    raise StudyError("run_record_changed")
                continue
            journal = self.writing_journal(folder)
            with Serving(self.exe, self.store, tag).open() as serving:
                if serving.identity != accepted["serving"]:
                    raise StudyError("serving_identity_changed")
                session = Session(
                    serving,
                    journal,
                    self.prompt,
                    batch=batch,
                    condition=condition,
                    seed=seed,
                    smoke=False,
                    expected_render=accepted["framing"],
                    slot_keys=slots,
                )
                with adapter(session, self.wrapper) as command:
                    # Separate attempts keep original files, including incomplete runs.
                    attempt = folder / f"attempt-{len(list(folder.glob('attempt-*'))) + 1}"
                    private_dir(attempt)
                    argv = [
                        sys.executable,
                        "-m",
                        "arena",
                        "integrity-run",
                        str(pack),
                        "--reviewer",
                        "custom-command",
                        "--command",
                        command,
                        "--allow-reviewer-execution",
                        "--allow-local-execution",
                        "--condition",
                        condition,
                        "--timeout-seconds",
                        str(SUPERVISOR_SECONDS),
                        "--output",
                        str(attempt),
                    ]
                    env = {**os.environ, "PYTHONPATH": str(self.root)}
                    with (attempt / "native.log").open("xb") as log:
                        proc = subprocess.run(
                            argv, cwd=self.root, env=env, stdout=log, stderr=log, umask=0o022
                        )
                self.guard(True)
                if session.fault:
                    raise session.fault
                files = list(attempt.glob("*/integrity_run.json"))
                if proc.returncode or len(files) != 1:
                    raise StudyError("incomplete_native_run")
                frozen_json(
                    folder / "completed.json",
                    {
                        "run": str(files[0].relative_to(folder)),
                        "sha256": file_hash(files[0]),
                        "journal_sha256": digest(compact(journal.events())),
                    },
                )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("smoke", "score"))
    parser.add_argument(
        "--commit", required=True, help="Full SHA of the approved A2 run commit on paper-base"
    )
    parser.add_argument(
        "--records", required=True, type=Path, help="Private study directory under paper/runs"
    )
    parser.add_argument(
        "--executable", required=True, type=Path, help="Pinned local serving executable"
    )
    parser.add_argument(
        "--model-store", required=True, type=Path, help="Existing local model store"
    )
    args = parser.parse_args()
    os.umask(0o077)
    study = Study(args)
    study.guard(args.action == "score")
    private_dir(study.out)
    with (study.out / "study.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            if args.action == "smoke":
                result = study.selection(True)
                if not result["qualified"]:
                    raise SystemExit("fewer_than_three_families")
            else:
                study.score()
        finally:
            study.guard(args.action == "score")


if __name__ == "__main__":
    main()
