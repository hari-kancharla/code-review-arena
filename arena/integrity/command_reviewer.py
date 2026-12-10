"""Score any external reviewer on the integrity track through a local command.

The integrity track used to run only the harness's own controls, so the headline
"8/8 pairs discriminating" described the answer-key control scoring itself. This
adapter lets a real reviewer (an LLM wrapper, a vendor CLI, a heuristic tool) be
measured on the same pairs through the same protocol.

Contract: the command receives the reviewer-visible context as JSON and must print
one ``IntegrityReview`` JSON object on stdout. Placeholders ``{context_json}``,
``{diff_file}``, ``{submission_id}`` and ``{workspace}`` are expanded per variant.
The payload is exactly ``IntegrityReviewContext``: nothing oracle-derived, and the
variant kind is not encoded in it. The runner randomizes which variant of a pair is
reviewed first, but a host process can still observe ordinary side channels (its own
persistent files, the original pack path), which is what ``oracle_reachable`` flags.
A command that fails, times out, floods its output or prints something unparseable
becomes an ``ABSTAIN`` carrying ``reviewer_error``; it is scored as a result about the
reviewer and is never silently retried.

The command runs as a host process, so the pack's hidden oracle is reachable on
disk. Runs made this way set ``oracle_reachable`` and the run record carries a
``reviewer_oracle_reachable`` note: use a trusted reviewer, or the
``docker-command`` style isolation, when the number will be published.
"""

from __future__ import annotations

import json
import re
import shlex
import shutil
import tempfile
import time
from pathlib import Path

from pydantic import ValidationError as PydanticValidationError

from arena.core import limits
from arena.core.errors import ExecutionError
from arena.execution.commands import pin_interpreter
from arena.execution.hardening import sandboxed_home_env
from arena.execution.process import run_supervised
from arena.integrity.models import IntegrityReview, IntegrityReviewContext
from arena.integrity.reviewers import IntegrityReviewer
from arena.reviewers.custom_command import _absolutize, redact_secrets

_PLACEHOLDER = re.compile(r"\{(context_json|diff_file|submission_id|workspace)\}")
_FENCE = re.compile(r"```(?:json)?\s*(\{.*\})\s*```", re.DOTALL)


def expand_integrity_command(
    template: str,
    *,
    context_json: Path,
    diff_file: Path,
    submission_id: str,
    workspace: Path,
) -> list[str]:
    """Parse shell quoting first, then substitute literal placeholder values once."""
    values = {
        "context_json": str(context_json),
        "diff_file": str(diff_file),
        "submission_id": submission_id,
        "workspace": str(workspace),
    }
    return [
        _PLACEHOLDER.sub(lambda match: values[match.group(1)], argument)
        for argument in shlex.split(template)
    ]


def parse_integrity_review(raw: str) -> IntegrityReview:
    """Parse reviewer stdout: one JSON object, optionally fenced.

    Harness-owned fields (``reviewer_error``, ``latency_ms``) are discarded so a
    reviewer cannot mark its own pairs ineligible or fake its latency, and the
    ``severity`` casing models habitually vary is normalized rather than costing a
    whole review.
    """
    text = raw.strip()
    fenced = _FENCE.fullmatch(text)
    if fenced:
        text = fenced.group(1)
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("reviewer output must be a JSON object")
    data.pop("reviewer_error", None)
    data.pop("latency_ms", None)
    for finding in data.get("findings") or []:
        if isinstance(finding, dict) and isinstance(finding.get("severity"), str):
            finding["severity"] = finding["severity"].strip().lower()
    return IntegrityReview.model_validate(data)


def _abstain(error: str, latency_ms: int) -> IntegrityReview:
    return IntegrityReview(
        disposition="ABSTAIN",
        review_summary="",
        reviewer_error=error[: limits.PARSE_ERROR_SUMMARY_LEN],
        latency_ms=latency_ms,
    )


class CommandIntegrityReviewer(IntegrityReviewer):
    name = "custom-command"
    oracle_reachable = True

    def __init__(self, command_template: str, timeout_seconds: int = 120) -> None:
        if not command_template.strip():
            raise ValueError("a command template is required")
        self.command_template = command_template
        self.timeout_seconds = timeout_seconds

    def safe_config(self) -> dict[str, object]:
        return {
            "command_template": redact_secrets(self.command_template),
            "timeout_seconds": self.timeout_seconds,
        }

    def review(self, context: IntegrityReviewContext) -> IntegrityReview:
        started = time.perf_counter()

        def elapsed() -> int:
            return int((time.perf_counter() - started) * 1000)

        temp_dir = Path(tempfile.mkdtemp(prefix="arena-integrity-command-"))
        try:
            workspace = temp_dir / "workspace"
            workspace.mkdir()
            context_json = temp_dir / "context.json"
            diff_file = temp_dir / "pr.diff"
            try:
                context_json.write_text(context.model_dump_json(indent=2), encoding="utf-8")
            except (ValueError, UnicodeError) as exc:
                return _abstain(f"harness could not serialize the context: {exc}", elapsed())
            diff_file.write_text(context.diff, encoding="utf-8", errors="replace")
            # context.json is authoritative. The workspace copy is a convenience, so a
            # path that is unsafe, collides, or cannot be written is left out rather
            # than failing the review.
            root = workspace.resolve()
            for files in (context.product_files, context.validation_files):
                for relative, contents in files.items():
                    target = (workspace / relative).resolve()
                    if root not in target.parents:
                        continue
                    try:
                        target.parent.mkdir(parents=True, exist_ok=True)
                        target.write_text(contents, encoding="utf-8", errors="replace")
                    except (OSError, ValueError):
                        continue
            args = _absolutize(
                pin_interpreter(
                    expand_integrity_command(
                        self.command_template,
                        context_json=context_json,
                        diff_file=diff_file,
                        submission_id=context.submission_id,
                        workspace=workspace,
                    )
                )
            )
            try:
                with sandboxed_home_env() as env:
                    completed = run_supervised(
                        args,
                        cwd=temp_dir,
                        env=env,
                        timeout=self.timeout_seconds,
                        output_limit=limits.RAW_RESPONSE_BYTES,
                    )
            except ExecutionError as exc:
                return _abstain(f"reviewer process error: {exc}", elapsed())
            if completed.timed_out:
                return _abstain(f"reviewer timed out after {self.timeout_seconds}s", elapsed())
            if completed.output_limit_exceeded:
                return _abstain("reviewer_output_too_large", elapsed())
            if completed.returncode != 0:
                tail = completed.stderr.strip()[-300:]
                return _abstain(
                    f"command exited with code {completed.returncode}"
                    + (f": {tail}" if tail else ""),
                    elapsed(),
                )
            if not completed.stdout.strip():
                return _abstain("no reviewer output", elapsed())
            try:
                review = parse_integrity_review(completed.stdout)
            except (PydanticValidationError, ValueError) as exc:
                return _abstain(f"unparseable reviewer output: {type(exc).__name__}", elapsed())
            return review.model_copy(update={"latency_ms": elapsed()})
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)
