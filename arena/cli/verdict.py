"""The one-line repair verdict a run leads with.

A run used to open with ``review_quality_score``, a detection-flavoured number that
a reviewer proposing no working patch can still score 91 on. The thing the harness
exists to answer is whether the proposed patch repaired the case, so that is the
first line, stated in the same three outcomes the README promises, with the
strength of the evidence attached.

``REPAIR VERIFIED`` requires runner-attested test evidence. Today every executor
records ``candidate_influenced`` evidence (the patched code shares a process with
the JUnit writer, see ``arena/execution/test_evidence.py``), so a passing run is
reported as ``REPAIR PASSED`` with that caveat instead of being over-claimed.
"""

from __future__ import annotations

from dataclasses import dataclass

from arena.core.models import CaseResult, RunResult


@dataclass(frozen=True)
class RepairVerdict:
    label: str  # REPAIR VERIFIED | REPAIR PASSED | REPAIR FAILED | NOT MEASURED
    detail: str
    style: str  # rich style name


def _executed(item: CaseResult) -> bool:
    return bool(item.tests_ran) and "execution_inconclusive" not in (
        item.deterministic_case_score.failure_reasons if item.deterministic_case_score else []
    )


def repair_verdict(result: RunResult) -> RepairVerdict:
    if result.mode == "review":
        return RepairVerdict(
            "NOT MEASURED",
            "review-only mode: no patch was applied or tested "
            "(add --mode full --allow-local-execution to measure repair)",
            "yellow",
        )
    eligible = [
        item
        for item in result.case_results
        if item.deterministic_case_score and item.deterministic_case_score.validation_eligible
    ]
    if not eligible:
        return RepairVerdict(
            "NOT MEASURED", "no case had an execution-backed validation gate", "yellow"
        )
    unexecuted = [item for item in eligible if not _executed(item)]
    if unexecuted:
        return RepairVerdict(
            "NOT MEASURED",
            f"tests did not execute for {len(unexecuted)} of {len(eligible)} cases "
            f"(execution backend: {result.execution_backend}); no repair was judged "
            "(start Docker or pass --allow-local-execution)",
            "yellow",
        )
    skipped = len(result.skipped_case_ids)
    incomplete = bool(skipped or result.budget_stopped_reason)
    coverage = ""
    if incomplete:
        reason = f", {result.budget_stopped_reason}" if result.budget_stopped_reason else ""
        coverage = f"; run incomplete: {skipped} case(s) skipped{reason}"
    passed = [item for item in eligible if item.deterministic_pass is True]
    count = f"{len(passed)}/{len(eligible)}"
    if len(passed) < len(eligible):
        return RepairVerdict(
            "REPAIR FAILED",
            f"{count} patches passed the gates (bugs detected in {result.bugs_found} of "
            f"{result.case_count} cases){coverage}",
            "red",
        )
    if incomplete:
        return RepairVerdict(
            "NOT MEASURED",
            f"{count} executed patches passed, but the run did not cover the whole pack{coverage}",
            "yellow",
        )
    if all(item.test_evidence_scope == "runner_attested" for item in passed):
        return RepairVerdict("REPAIR VERIFIED", f"{count} patches passed the gates", "green")
    return RepairVerdict(
        "REPAIR PASSED",
        f"{count} patches passed the gates; test evidence is candidate-influenced "
        "(not runner-attested), so treat as unverified",
        "yellow",
    )
