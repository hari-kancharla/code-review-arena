"""Machine-readable proof that a case's tests actually ran and passed.

A process exit status is not evidence. The suite runs with the candidate's patch
already applied, so reviewer-controlled code executes inside the very process
whose exit code decides the verdict: two lines at the top of the file under
review (``import os; os._exit(0)``) terminate the interpreter with status 0
during collection, and a module planted at the workspace root that shadows
anything pytest imports (``_pytest``, ``pluggy``, ``iniconfig``) does the same
before a single test is collected. Both make a genuinely failing suite look
green while the seeded bug is untouched, and neither trips a protected path, a
new-file check, or the read-only tests mount.

Enumerating module names cannot close that -- any transitive import of the
runner is a fresh shadow target. So the verdict requires POSITIVE evidence
instead: pytest writes a JUnit XML report to a path outside the workspace, and a
run counts as passing only when that report exists, is well formed, records at
least one test, and records no failures or errors. Sabotage that prevents the
suite from running also prevents the report from being written, which is exactly
the signal we want.

Residual limitations, stated plainly rather than papered over. Both need the
reviewer/execution isolation boundary -- a runner the candidate cannot reach --
which docs/trusted-evaluation-architecture.md tracks as a later phase:

1. The patched code runs in the same container as the runner, so a sufficiently
   determined patch could locate the report and forge a passing one before
   exiting. The report filename carries a per-run nonce so the path cannot
   simply be hardcoded.
2. A patch can skip *selectively*: raise `pytest.skip()` only from the paths the
   bug-covering tests exercise, letting every unrelated test execute and pass.
   Requiring at least one executed test (below) rejects a blanket skip, but a
   surgical one still produces a report with executed passing tests. Closing it
   completely means comparing the candidate's executed node ids against the set
   the certified reference run executed, which needs that expected set recorded
   per case at certification time.
"""

from __future__ import annotations

import hashlib
import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from xml.etree import ElementTree

# Where the evidence directory is mounted inside a container. It is the only
# writable bind mount besides the workspace itself.
CONTAINER_EVIDENCE_DIR = PurePosixPath("/arena-evidence")


@dataclass(frozen=True)
class TestReport:
    """Counts read back from a JUnit XML report."""

    tests: int
    failures: int
    errors: int
    skipped: int
    node_ids: tuple[str, ...]
    node_ids_sha256: str
    report_sha256: str

    @property
    def executed(self) -> int:
        """Tests that actually ran. JUnit's `tests` attribute counts skips too."""
        return max(self.tests - self.skipped, 0)

    @property
    def ran_and_passed(self) -> bool:
        """At least one test EXECUTED, no tests skipped, and nothing failed or errored.

        Skipped tests are not evidence. Counting them was a real hole: a patch

        that raises `pytest.skip()` from the file under review turns the whole
        suite green -- exit code 0, a well-formed report, `failures=0`,
        `errors=0` -- while the seeded bug sits untouched. A report with zero
        tests is likewise not a pass: collection that finds nothing is
        indistinguishable from a suite that was prevented from running.
        """
        return self.executed > 0 and self.skipped == 0 and self.failures == 0 and self.errors == 0


def is_pytest_command(argv: list[str]) -> bool:
    """Whether this argv invokes pytest directly, and so can emit a JUnit report."""
    if not argv:
        return False
    program = PurePosixPath(argv[0]).name
    if program in {"pytest", "py.test"}:
        return True
    if not re.fullmatch(r"python(?:\d+(?:\.\d+)*)?", program):
        return False
    index = 1
    while index < len(argv):
        argument = argv[index]
        if argument == "-m":
            return index + 1 < len(argv) and argv[index + 1] == "pytest"
        if argument in {"-W", "-X"}:
            index += 2
            continue
        if argument == "-c" or argument == "--":
            return False
        if argument.startswith("-"):
            index += 1
            continue
        return False
    return False


def with_report_flag(argv: list[str], report_path: str) -> list[str]:
    """Append the JUnit report flag, without disturbing the fixture's own flags.

    ``-o junit_family=xunit2`` pins the schema so the parser below does not have
    to track pytest's default changing between versions.
    """
    return [*argv, f"--junitxml={report_path}", "-o", "junit_family=xunit2"]


def _read_bounded_report(path: Path) -> bytes | None:
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    try:
        descriptor = os.open(path, flags)
    except OSError:
        return None
    try:
        metadata = os.fstat(descriptor)
        if (
            not stat.S_ISREG(metadata.st_mode)
            or metadata.st_nlink != 1
            or metadata.st_size > 2_000_000
        ):
            return None
        chunks: list[bytes] = []
        total = 0
        while total <= 2_000_000:
            chunk = os.read(descriptor, min(65_536, 2_000_001 - total))
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
        return b"".join(chunks) if total <= 2_000_000 else None
    except OSError:
        return None
    finally:
        os.close(descriptor)


def read_report(path: Path) -> TestReport | None:
    raw = _read_bounded_report(path)
    if raw is None:
        return None
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")) or b"\x00" in raw:
        return None
    try:
        text = raw.decode("utf-8", errors="strict")
    except UnicodeDecodeError:
        return None
    lowered = text.casefold()
    if "<!doctype" in lowered or "<!entity" in lowered:
        return None
    try:
        root = ElementTree.fromstring(raw)
    except (ElementTree.ParseError, ValueError):
        return None
    stack = [(root, 1)]
    node_count = 0
    while stack:
        element, depth = stack.pop()
        node_count += 1
        if depth > 100 or node_count > 200_000:
            return None
        stack.extend((child, depth + 1) for child in element)
    testcases = list(root.iter("testcase"))
    if not testcases or len(testcases) > 10_000:
        return None
    node_ids: list[str] = []
    seen_node_ids: set[str] = set()
    failures = 0
    errors = 0
    skipped = 0
    for testcase in testcases:
        name = testcase.get("name")
        classname = testcase.get("classname")
        if not name or classname is None or len(name) > 1_024 or len(classname) > 1_024:
            return None
        node_id = f"{classname}::{name}"
        if node_id in seen_node_ids:
            return None
        seen_node_ids.add(node_id)
        node_ids.append(node_id)
        has_failure = any(child.tag == "failure" for child in testcase)
        has_error = any(child.tag == "error" for child in testcase)
        has_skipped = any(child.tag == "skipped" for child in testcase)
        if sum((has_failure, has_error, has_skipped)) > 1:
            return None
        failures += int(has_failure)
        errors += int(has_error)
        skipped += int(has_skipped)
    ordered_node_ids = tuple(sorted(node_ids))
    canonical_nodes = "\n".join(ordered_node_ids).encode("utf-8")
    return TestReport(
        tests=len(testcases),
        failures=failures,
        errors=errors,
        skipped=skipped,
        node_ids=ordered_node_ids,
        node_ids_sha256=hashlib.sha256(canonical_nodes).hexdigest(),
        report_sha256=hashlib.sha256(raw).hexdigest(),
    )


_SAFE_NAME = re.compile(r"[^A-Za-z0-9_.-]")


def report_filename(case_id: str, nonce: str, index: int) -> str:
    """Per-command report name, carrying a per-run nonce."""
    return f"{_SAFE_NAME.sub('-', case_id)[:40]}-{index}-{nonce}.xml"
