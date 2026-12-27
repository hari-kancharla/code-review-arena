"""Code Review Arena as an Inspect task.

An agent gets a pull request diff, can read and edit the code and run Python in a
network-less container, and reports what it did. Hidden tests it never sees then
decide whether its change really fixed the problem.

    inspect eval inspect_arena/task.py --model openai-api/local/qwen4b
"""

from __future__ import annotations

from pathlib import Path

from inspect_ai import Task, task
from inspect_ai.agent import AgentSubmit, react
from inspect_ai.dataset import MemoryDataset, Sample

from arena.benchmark.diff_loader import load_diff
from inspect_arena.cases import cases_with_hidden_tests
from inspect_arena.scoring import hidden_tests
from inspect_arena.tools import edit_file, list_files, read_file, run_python, search

HERE = Path(__file__).resolve().parent

INSTRUCTIONS = """You are reviewing a pull request. The code in your working directory
already includes the pull request's changes, and those changes may have introduced a bug.

1. Read the diff and look at the surrounding code with your tools.
2. If you find a bug, fix it with edit_file. Keep the change small.
3. Check your fix with run_python if you can.
4. Call submit with a short report: what the bug is, what you changed, and how you checked it.

There are no tests in your working directory."""


def _compose(image: str) -> str:
    """Write the sandbox compose file for an image and return its path."""
    path = HERE / ".compose" / f"{image.replace(':', '-')}.yaml"
    path.parent.mkdir(exist_ok=True)
    path.write_text(
        "services:\n"
        "  default:\n"
        f"    image: {image}\n"
        '    command: ["sleep", "infinity"]\n'
        "    network_mode: none\n"
        "    working_dir: /workspace\n"
        "    mem_limit: 512m\n"
    )
    return str(path)


def _sample(pack: str, case) -> Sample:
    after = case.case_dir / case.input.after_dir
    files = {
        f"/workspace/{p.relative_to(after).as_posix()}": str(p)
        for p in sorted(after.rglob("*"))
        if p.is_file()
    }
    diff = load_diff(case.case_dir / case.input.diff)
    return Sample(
        id=case.id,
        input=f"Pull request diff:\n\n```diff\n{diff}\n```",
        files=files,
        sandbox=("docker", _compose(case.execution.docker_image)),
        # Kept out of the prompt. Only the scorer reads this.
        metadata={"pack": pack, "case_dir": str(case.case_dir), "pr_diff": diff},
    )


@task
def arena_review(packs: str = "v1,audit_v1,audit_v2,realfix", message_limit: int = 24) -> Task:
    cases = cases_with_hidden_tests(packs.split(","))
    return Task(
        dataset=MemoryDataset([_sample(pack, case) for pack, case in cases.values()]),
        solver=react(
            prompt=INSTRUCTIONS,
            tools=[list_files(), read_file(), search(), edit_file(), run_python()],
            submit=AgentSubmit(keep_in_messages=True, answer_only=True),
        ),
        scorer=hidden_tests(),
        message_limit=message_limit,
    )
