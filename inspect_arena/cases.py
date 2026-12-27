"""Load Code Review Arena cases for use inside Inspect."""

from __future__ import annotations

import os
from pathlib import Path

from arena.benchmark.case_loader import load_cases
from arena.core.models import BenchmarkCase

ROOT = Path(__file__).resolve().parent.parent
REALFIX = Path(os.getenv("REALFIX_PACK", ROOT.parent / "realfix-benchmark/packs/realfix_pilot_v1"))
TOY_IMAGE = os.getenv("ARENA_BENCH_IMAGE", "arena-bench:1")

PACKS = {
    "v1": ROOT / "benchmark_sets/v1",
    "audit_v1": ROOT / "benchmark_sets/audit_v1",
    "audit_v2": ROOT / "benchmark_sets/audit_v2",
    "realfix": REALFIX,
}


def cases_with_hidden_tests(packs: list[str]) -> dict[str, tuple[str, BenchmarkCase]]:
    """case_id -> (pack name, case). Cases without executable tests have no ground truth."""
    found: dict[str, tuple[str, BenchmarkCase]] = {}
    for pack in packs:
        for case in load_cases(PACKS[pack]):
            if not (case.execution.run_tests and case.execution.test_command):
                continue
            if not case.execution.docker_image:
                # Run model-written code in a container, never on the host.
                execution = case.execution.model_copy(update={"docker_image": TOY_IMAGE})
                case = case.model_copy(update={"execution": execution})
            found[case.id] = (pack, case)
    return found
