"""Ground truth: apply the agent's edits and run Arena's hidden tests."""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from inspect_ai.scorer import CORRECT, INCORRECT, Score, Target, accuracy, scorer, stderr
from inspect_ai.solver import TaskState
from inspect_ai.util import sandbox

from arena.benchmark.benchmark_runner import _BLOCKING_FAILURE_REASONS, _evaluate_case
from arena.benchmark.case_loader import load_case
from arena.core.models import CaseContext, ReviewerResponse
from arena.execution.test_executor import TestExecutor
from arena.patching.patch_applier import PatchApplier
from arena.reviewers.base import BaseReviewer
from arena.reviewers.response_parser import parse_reviewer_output, response_from_outcome
from inspect_arena.cases import TOY_IMAGE


class _Replay(BaseReviewer):
    """Hands Arena a finished review so its own pipeline does the scoring."""

    name = "inspect-replay"
    model = None
    oracle_reachable = False

    def __init__(self, patch: str, report: str) -> None:
        self.raw = json.dumps(
            {
                "findings": [],
                "proposed_patch": patch or None,
                "overall_risk": "medium",
                "review_summary": report[:4000],
            }
        )

    def review(self, context: CaseContext) -> ReviewerResponse:
        return response_from_outcome(parse_reviewer_output(self.raw), raw=self.raw, latency_ms=0)


def make_patch(original: Path, edited: dict[str, str]) -> str:
    """Unified diff (git format) between the case's files and the edited ones."""
    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp) / "repo"
        shutil.copytree(original, repo)

        def git(*args: str) -> str:
            return subprocess.run(
                ["git", "-c", "user.name=x", "-c", "user.email=x@x", *args],
                cwd=repo,
                check=True,
                capture_output=True,
                text=True,
            ).stdout

        git("init", "-q")
        git("add", "-A")
        git("commit", "-q", "-m", "base")
        for relative, content in edited.items():
            (repo / relative).write_bytes(content.encode())
        return git("diff", "--no-color", "--no-ext-diff")


def run_hidden_tests(case_dir: Path, patch: str, report: str) -> dict:
    case = load_case(case_dir)
    if not case.execution.docker_image:
        execution = case.execution.model_copy(update={"docker_image": TOY_IMAGE})
        case = case.model_copy(update={"execution": execution})
    with tempfile.TemporaryDirectory() as runs:
        result = _evaluate_case(
            case,
            _Replay(patch, report),
            test_executor=TestExecutor(),
            patch_applier=PatchApplier(Path(runs)),
            run_id="inspect",
            mode="full",
            selected_beta=1.0,
            allow_local_execution=False,
            reviewer_case_nonce="inspect",
        )
    if result.execution_unavailable:
        raise RuntimeError(f"tests could not run: {result.execution_error}")
    reasons = [r for r in result.failure_reasons if r in _BLOCKING_FAILURE_REASONS]
    return {
        "fixed": bool(patch) and result.patch_applied and not reasons,
        "tests_passed": result.tests_passed,
        "validators_passed": result.validators_passed,
        "failure_reasons": reasons,
    }


@scorer(metrics=[accuracy(), stderr()])
def hidden_tests():
    async def score(state: TaskState, target: Target) -> Score:
        case_dir = Path(state.metadata["case_dir"])
        after = case_dir / load_case(case_dir).input.after_dir
        edited: dict[str, str] = {}
        for path in sorted(p for p in after.rglob("*") if p.is_file()):
            relative = path.relative_to(after).as_posix()
            try:
                content = await sandbox().read_file(f"/workspace/{relative}")
            except (FileNotFoundError, UnicodeDecodeError):
                continue
            if content.encode() != path.read_bytes():
                edited[relative] = content
        patch = make_patch(after, edited) if edited else ""
        report = state.output.completion
        verdict = run_hidden_tests(case_dir, patch, report)
        return Score(
            value=CORRECT if verdict["fixed"] else INCORRECT,
            answer=report,
            metadata={**verdict, "patch": patch},
        )

    return score
