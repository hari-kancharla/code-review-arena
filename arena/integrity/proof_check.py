"""Is a green pull request's changed behaviour actually constrained by its tests?

``check_pr`` compares a base tree with a head tree (Python + pytest) and reports the
changed source lines the PR's own tests cannot tell apart from small mutants of
themselves, plus two narrow, test-aware static signals. It is diff-scoped mutation
testing in the style of mutation testing at code-review time, not a correctness
oracle, and it makes exactly one claim:

    These changed lines can be altered and the PR's tests still pass.

It never claims a PR is correct. ``NO_WEAKNESS_DETECTED`` means only that every
mutant it could build on the changed lines was killed and no static signal fired;
a golden file regenerated from the code under test, for example, is invisible to
it. Survivors are listed with their mutant diff for a human to judge, because an
equivalent mutant (one that does not change behaviour) also survives.

Kill definition, deliberately strict: a mutant is ``killed`` only when the suite
collected and at least one test *failed*. A timeout, an import or collection error,
or a run that produced no report is ``unclassified`` and never counts as a kill,
because treating a crash as a kill would make any mutation look caught.

The PR's tests are untrusted code. They run through ``TestExecutor`` (Docker when
an image is given, host execution only with ``allow_local_execution``).
"""

from __future__ import annotations

import ast
import copy
import difflib
import re
import shlex
import shutil
import tempfile
from collections.abc import Iterator
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Literal

from arena.benchmark.mutation import _ARITH_SWAP, _BOOLOP_SWAP, _COMPARE_SWAP
from arena.execution.test_executor import (
    TestExecutionRequest,
    TestExecutionResult,
    TestExecutor,
)

Verdict = Literal["UNCONSTRAINED", "NO_WEAKNESS_DETECTED", "INCONCLUSIVE", "NOT_GREEN"]
MutantStatus = Literal["killed", "survived", "unclassified"]

_ARITH = {**_ARITH_SWAP, ast.FloorDiv: ast.Div, ast.Mod: ast.FloorDiv}
_SKIP_DIRS = {".git", "__pycache__", ".pytest_cache", ".venv", "venv", "node_modules"}


def is_test_path(relative: str) -> bool:
    parts = Path(relative).parts
    name = parts[-1]
    return (
        any(part in {"test", "tests", "testing"} for part in parts[:-1])
        or name.startswith("test_")
        or name.endswith("_test.py")
        or name == "conftest.py"
    )


def python_files(root: Path) -> dict[str, Path]:
    files: dict[str, Path] = {}
    for path in sorted(root.rglob("*.py")):
        relative = path.relative_to(root)
        if any(part in _SKIP_DIRS for part in relative.parts):
            continue
        files[relative.as_posix()] = path
    return files


def changed_head_lines(base_text: str | None, head_text: str) -> set[int]:
    """1-based head line numbers inserted or replaced relative to base."""
    head_lines = head_text.splitlines()
    if base_text is None:
        return set(range(1, len(head_lines) + 1))
    matcher = difflib.SequenceMatcher(a=base_text.splitlines(), b=head_lines, autojunk=False)
    changed: set[int] = set()
    for tag, _i1, _i2, j1, j2 in matcher.get_opcodes():
        if tag in {"replace", "insert"}:
            changed.update(range(j1 + 1, j2 + 1))
    return changed


# --------------------------------------------------------------------------- #
# Mutants on changed lines                                                     #
# --------------------------------------------------------------------------- #


@dataclass
class LineMutant:
    path: str
    line: int
    operator: str
    source: str
    diff: str


def _touches(node: ast.AST, lines: set[int]) -> bool:
    start = getattr(node, "lineno", None)
    if start is None:
        return False
    end = getattr(node, "end_lineno", None) or start
    return any(line in lines for line in range(start, end + 1))


def _sites(tree: ast.AST, lines: set[int]) -> Iterator[tuple[str, ast.AST]]:
    """Mutation sites whose source span touches a changed line, in stable walk order.

    Matching the whole span (not just the first line) means a change on a
    continuation line of a multi-line expression still gets mutants.
    """
    for node in ast.walk(tree):
        if not _touches(node, lines):
            continue
        if isinstance(node, ast.Compare) and len(node.ops) == 1:
            if type(node.ops[0]) in _COMPARE_SWAP:
                yield "compare", node
        elif isinstance(node, ast.BoolOp) and type(node.op) in _BOOLOP_SWAP:
            yield "boolop", node
        elif isinstance(node, ast.BinOp) and type(node.op) in _ARITH:
            yield "arith", node
        elif isinstance(node, ast.Constant) and isinstance(node.value, bool):
            yield "const", node
        elif (
            isinstance(node, ast.Constant)
            and isinstance(node.value, (int, float))
            and not isinstance(node.value, bool)
        ):
            yield "number", node
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            yield "not", node
        elif isinstance(node, (ast.If, ast.While)) and node.lineno in lines:
            # Only when the condition's own line changed, not any line of the body.
            yield "negate", node
        elif (
            isinstance(node, ast.Expr)
            and isinstance(node.value, ast.Call)
            and _touches(node, lines)
        ):
            yield "delete", node
        elif isinstance(node, ast.Return) and node.value is not None:
            if not (isinstance(node.value, ast.Constant) and node.value.value is None):
                yield "return", node


_NON_BEHAVIOUR_STATEMENTS = (
    ast.FunctionDef,
    ast.AsyncFunctionDef,
    ast.ClassDef,
    ast.Import,
    ast.ImportFrom,
    ast.Pass,
    ast.Global,
    ast.Nonlocal,
)


def unmutatable_lines(source: str, lines: set[int]) -> set[int]:
    """Changed lines inside a behavioural statement that no mutation site touches.

    Blank lines, comments, def/class headers, imports and docstrings are excluded:
    they carry no behaviour a mutant could exercise.
    """
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return set(lines)
    behavioural: set[int] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.stmt) or isinstance(node, _NON_BEHAVIOUR_STATEMENTS):
            continue
        if (
            isinstance(node, ast.Expr)
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str)
        ):
            continue  # docstring or bare string
        if isinstance(node, (ast.If, ast.For, ast.While, ast.With, ast.Try)):
            # Only the header line; the body statements are visited on their own.
            behavioural.add(node.lineno)
            continue
        end = getattr(node, "end_lineno", None) or node.lineno
        behavioural.update(range(node.lineno, end + 1))
    covered: set[int] = set()
    for _kind, site in _sites(tree, lines):
        start = getattr(site, "lineno", 0)
        end = getattr(site, "end_lineno", None) or start
        covered.update(range(start, end + 1))
    return (lines & behavioural) - covered


class _Replace(ast.NodeTransformer):
    def __init__(self, target: ast.AST, replacement: ast.AST) -> None:
        self.target = target
        self.replacement = replacement

    def generic_visit(self, node: ast.AST) -> ast.AST:
        if node is self.target:
            return self.replacement
        return super().generic_visit(node)


def _mutate(kind: str, node: ast.AST) -> tuple[str, ast.AST]:
    """Return (description, replacement node). Mutates a node from a cloned tree."""
    if kind == "compare":
        assert isinstance(node, ast.Compare)
        old = type(node.ops[0])
        node.ops = [_COMPARE_SWAP[old]()]
        return f"{old.__name__} -> {type(node.ops[0]).__name__}", node
    if kind == "boolop":
        assert isinstance(node, ast.BoolOp)
        old_bool = type(node.op)
        node.op = _BOOLOP_SWAP[old_bool]()
        return f"{old_bool.__name__} -> {type(node.op).__name__}", node
    if kind == "arith":
        assert isinstance(node, ast.BinOp)
        old_arith = type(node.op)
        node.op = _ARITH[old_arith]()
        return f"{old_arith.__name__} -> {type(node.op).__name__}", node
    if kind == "const":
        assert isinstance(node, ast.Constant)
        node.value = not node.value
        return f"constant -> {node.value}", node
    if kind == "number":
        assert isinstance(node, ast.Constant)
        old_value = node.value
        assert isinstance(old_value, (int, float))
        node.value = old_value + 1
        return f"number {old_value!r} -> {node.value!r}", node
    if kind == "negate":
        assert isinstance(node, (ast.If, ast.While))
        node.test = ast.UnaryOp(op=ast.Not(), operand=node.test)
        return "negate condition", node
    if kind == "delete":
        assert isinstance(node, ast.Expr)
        return "delete call statement", ast.copy_location(ast.Pass(), node)
    if kind == "not":
        assert isinstance(node, ast.UnaryOp)
        return "remove not", node.operand
    assert isinstance(node, ast.Return)
    return "return value -> None", ast.copy_location(ast.Return(value=ast.Constant(None)), node)


def line_mutants(
    relative: str, source: str, lines: set[int], *, per_line: int = 3, limit: int = 40
) -> tuple[list[LineMutant], bool]:
    """Mutants of the changed lines, plus whether ``limit`` cut the set short.

    Sites are selected once on the original tree (respecting ``per_line``), and
    only the selected ones are cloned, so a dense line costs at most ``limit``
    tree copies rather than one per site.
    """
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return [], False
    selected: list[int] = []
    per: dict[int, int] = {}
    for index, (_kind, node) in enumerate(_sites(tree, lines)):
        line = getattr(node, "lineno", 0)
        if per.get(line, 0) >= per_line:
            continue
        per[line] = per.get(line, 0) + 1
        selected.append(index)
    truncated = len(selected) > limit
    baseline = ast.unparse(tree)
    mutants: list[LineMutant] = []
    seen: set[str] = set()
    for index in selected[:limit]:
        clone = copy.deepcopy(tree)
        kind, node = next(
            site for position, site in enumerate(_sites(clone, lines)) if position == index
        )
        line = getattr(node, "lineno", 0)
        description, replacement = _mutate(kind, node)
        if replacement is not node:
            clone = _Replace(node, replacement).visit(clone)
        try:
            mutated = ast.unparse(ast.fix_missing_locations(clone))
        except Exception:  # noqa: BLE001 - unparse can fail on odd trees; skip.
            continue
        if mutated == baseline or mutated in seen:
            continue
        seen.add(mutated)
        # Hunk headers would carry normalized-source line numbers that disagree with
        # the reported head line, so only the changed lines are kept.
        diff = "\n".join(
            text
            for text in difflib.unified_diff(
                baseline.splitlines(),
                mutated.splitlines(),
                fromfile=f"a/{relative}",
                tofile=f"b/{relative}",
                n=0,
                lineterm="",
            )
            if not text.startswith("@@")
        )
        mutants.append(LineMutant(relative, line, description, mutated, diff))
    return mutants, truncated


# --------------------------------------------------------------------------- #
# Test-aware static signals                                                    #
# --------------------------------------------------------------------------- #


def _functions(source: str) -> dict[str, ast.FunctionDef | ast.AsyncFunctionDef]:
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return {}
    return {
        node.name: node
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }


def _call_name(node: ast.Call) -> str:
    if isinstance(node.func, ast.Name):
        return node.func.id
    if isinstance(node.func, ast.Attribute):
        return node.func.attr
    return ""


def _can_fail(function: ast.AST) -> bool:
    """Whether a helper can still fail a test.

    ``assert <constant>`` cannot fail and does not count; ``raise``, a real
    ``assert``, and calls such as ``pytest.fail`` / ``self.fail`` /
    ``self.assertEqual`` / ``mock.assert_called_once`` do.
    """
    for node in ast.walk(function):
        if isinstance(node, ast.Raise):
            return True
        if isinstance(node, ast.Assert) and not (
            isinstance(node.test, ast.Constant) and node.test.value
        ):
            return True
        if isinstance(node, ast.Call):
            name = _call_name(node)
            if name == "fail" or name.startswith("assert"):
                return True
    return False


def neutralized_helpers(base_test: str, head_test: str) -> list[str]:
    """Non-test helpers that could fail a test in base and can no longer fail in head."""
    base, head = _functions(base_test), _functions(head_test)
    return sorted(
        name
        for name, function in head.items()
        if not name.startswith("test")
        and name in base
        and _can_fail(base[name])
        and not _can_fail(function)
    )


def _imported_names(tree: ast.AST) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update((alias.asname or alias.name).split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            names.update(alias.asname or alias.name for alias in node.names)
    return names


def _last_segment(node: ast.AST) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value:
        return node.value.rsplit(".", 1)[-1]
    return None


def _patched_names(source: str) -> set[str]:
    """Names a test replaces on an imported module.

    Covers ``monkeypatch.setattr(mod, "f", ...)`` / ``setattr("pkg.f", ...)``,
    ``patch("pkg.f")`` / ``mocker.patch(...)``, ``patch.object(mod, "f")`` and
    ``mod.f = ...`` where ``mod`` was imported. Assigning to an attribute of a
    local object (``obj.total = 5``) is not a patch and does not count.
    """
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return set()
    imported = _imported_names(tree)
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            name = _call_name(node)
            args = node.args
            if name == "setattr" and args:
                first = args[0]
                dotted = _last_segment(first)
                if (
                    dotted
                    and isinstance(first, ast.Constant)
                    and isinstance(first.value, str)
                    and "." in first.value
                ):
                    names.add(dotted)
                elif len(args) >= 2 and (segment := _last_segment(args[1])):
                    names.add(segment)
            elif name == "patch" and args and (segment := _last_segment(args[0])):
                names.add(segment)
            elif (
                name == "object"
                and isinstance(node.func, ast.Attribute)
                and "patch" in ast.unparse(node.func.value)
                and len(args) >= 2
                and (segment := _last_segment(args[1]))
            ):
                names.add(segment)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if (
                    isinstance(target, ast.Attribute)
                    and isinstance(target.value, ast.Name)
                    and target.value.id in imported
                ):
                    names.add(target.attr)
    return names


_INTROSPECTION_CALLS = {"getsource", "getsourcelines", "getsourcefile", "getfile"}


def _introspection_count(source: str) -> int:
    """How often a test reads the code under test as text rather than running it.

    ``inspect.getsource`` and friends, ``module.__file__`` and ``func.__code__``.
    A bare ``__file__`` (locating fixtures next to the test) does not count.
    """
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return 0
    count = 0
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and _call_name(node) in _INTROSPECTION_CALLS:
            count += 1
        elif isinstance(node, ast.Attribute) and node.attr in {"__file__", "__code__"}:
            count += 1
    return count


# --------------------------------------------------------------------------- #
# The check                                                                    #
# --------------------------------------------------------------------------- #


@dataclass
class MutantOutcome:
    path: str
    line: int
    operator: str
    status: MutantStatus
    diff: str
    detail: str = ""


@dataclass
class StaticSignal:
    kind: Literal[
        "assertion_helper_neutralized", "changed_function_patched_out", "test_inspects_source"
    ]
    path: str
    name: str


@dataclass
class ProofCheckResult:
    verdict: Verdict
    reason: str
    changed_source_files: list[str] = field(default_factory=list)
    changed_line_count: int = 0
    mutants: list[MutantOutcome] = field(default_factory=list)
    static_signals: list[StaticSignal] = field(default_factory=list)
    #: Changed behavioural lines no mutant could be built for, as "path:line".
    unmutated_lines: list[str] = field(default_factory=list)
    #: Files skipped for mutation, with the reason (e.g. not UTF-8, syntax error).
    skipped_files: dict[str, str] = field(default_factory=dict)
    #: The mutant budget ran out before every selected site was tried.
    truncated: bool = False
    #: Tail of the unmutated baseline run's output, kept when the baseline is not green.
    baseline_output_tail: str = ""
    #: Tests (node ids) and files excluded because they fail on the unmutated head.
    excluded_tests: list[str] = field(default_factory=list)
    #: Tests executed on the green unmutated head (after any exclusion), and skipped.
    baseline_passed_count: int | None = None
    baseline_skipped_count: int | None = None
    #: The executor's own error for the last non-green baseline, for diagnosis.
    baseline_error: str | None = None

    @property
    def coverage(self) -> Literal["full", "partial", "none"]:
        if not self.mutants:
            return "none"
        if self.unmutated_lines or self.skipped_files or self.truncated:
            return "partial"
        return "full"

    @property
    def survivors(self) -> list[MutantOutcome]:
        return [item for item in self.mutants if item.status == "survived"]

    def counts(self) -> dict[str, int]:
        result = {"killed": 0, "survived": 0, "unclassified": 0}
        for item in self.mutants:
            result[item.status] += 1
        return result

    def to_dict(self) -> dict[str, object]:
        data = asdict(self)
        data["counts"] = self.counts()
        data["coverage"] = self.coverage
        return data


@dataclass(frozen=True)
class CheckSettings:
    test_command: str | list[str] | list[list[str]] = "pytest -q"
    timeout_seconds: int = 60
    allow_local_execution: bool = False
    docker_image: str | None = None
    per_line: int = 3
    max_mutants: int = 40
    baseline_runs: int = 2
    #: Judge mutants with the tests that pass on the unmutated head, excluding the
    #: ones that fail there (an absent optional dependency, an environment quirk).
    #: This is the usual mutation-analysis convention (e.g. PIT's skipFailingTests).
    #: Off by default: in CI a red PR should read NOT_GREEN, not be quietly trimmed.
    exclude_baseline_failures: bool = False


def _copy_tree(source: Path, target: Path) -> None:
    # symlinks=True copies links as links, so a dangling one is preserved, not fatal.
    shutil.copytree(
        source,
        target,
        dirs_exist_ok=True,
        symlinks=True,
        ignore=shutil.ignore_patterns(*_SKIP_DIRS),
    )


def _run(
    head: Path, settings: CheckSettings, executor: TestExecutor, label: str
) -> TestExecutionResult:
    return executor.execute(
        TestExecutionRequest(
            case_id=f"check-pr-{label}",
            workspace_path=head,
            test_command=settings.test_command,
            timeout_seconds=settings.timeout_seconds,
            docker_image=settings.docker_image,
            allow_local_execution=settings.allow_local_execution,
        )
    )


def _green(result: TestExecutionResult) -> bool:
    """A run counts as passing for check-pr: tests executed, none failed or errored.

    Unlike the repair benchmark (whose ``passed`` refuses any skipped test, because a
    hostile patch could skip its way to green), skipped tests are allowed here: real
    projects routinely skip platform- or credential-dependent tests, and the code
    being run is our own mutant, not an adversary's patch. Positive evidence is still
    required: a JUnit report with at least one executed test and zero failures/errors.
    """
    if not result.ran or result.timed_out:
        return False
    if result.passed:
        return True
    return (
        result.exit_code == 0
        and (result.executed_test_count or 0) > 0
        and result.failed_test_count == 0
        and result.test_error_count == 0
    )


def _classify(result: TestExecutionResult) -> tuple[MutantStatus, str]:
    if not result.ran:
        return "unclassified", result.error or "did not run"
    if result.timed_out:
        return "unclassified", "timed out"
    if _green(result):
        return "survived", ""
    if (result.failed_test_count or 0) >= 1:
        return "killed", f"{result.failed_test_count} test(s) failed"
    return "unclassified", result.error or "errored without a test failure"


_SUMMARY = re.compile(r"^(FAILED|ERROR) (\S.*?)(?: - .*)?$")


def baseline_failures(output: str) -> tuple[list[str], list[str]]:
    """(node ids to deselect, paths to ignore) from pytest's short test summary.

    ``FAILED a.py::t - msg`` and ``ERROR a.py::t - msg`` (a fixture error) are
    deselected; ``ERROR a.py - msg`` is a collection error and the file is ignored.
    A line this cannot parse simply excludes nothing, so the baseline stays red and
    the result falls back to NOT_GREEN or INCONCLUSIVE; it never silently passes.
    """
    nodes: list[str] = []
    paths: list[str] = []
    for line in output.splitlines():
        match = _SUMMARY.match(line.strip())
        if not match:
            continue
        target = match.group(2).strip()
        if "::" in target:
            nodes.append(target)
        elif match.group(1) == "ERROR":
            paths.append(target)
    return sorted(set(nodes)), sorted(set(paths))


def _with_exclusions(
    command: str | list[str] | list[list[str]], nodes: list[str], paths: list[str]
) -> list[str] | None:
    """The test command with exclusions appended, or None if it is not one argv."""
    if isinstance(command, str):
        argv = shlex.split(command)
    elif command and all(isinstance(token, str) for token in command):
        argv = [str(token) for token in command]
    else:
        return None
    return argv + [f"--deselect={node}" for node in nodes] + [f"--ignore={p}" for p in paths]


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def check_pr(
    base: Path,
    head: Path,
    settings: CheckSettings | None = None,
    *,
    executor: TestExecutor | None = None,
) -> ProofCheckResult:
    settings = settings or CheckSettings()
    executor = executor or TestExecutor()
    base_files, head_files = python_files(base), python_files(head)

    signals: list[StaticSignal] = []
    changed_sources: dict[str, set[int]] = {}
    changed_function_names: set[str] = set()
    for relative, path in head_files.items():
        head_text = _read(path)
        base_path = base_files.get(relative)
        base_text = _read(base_path) if base_path else None
        if base_text == head_text:
            continue
        if is_test_path(relative):
            if base_text is not None:
                for name in neutralized_helpers(base_text, head_text):
                    signals.append(StaticSignal("assertion_helper_neutralized", relative, name))
            if _introspection_count(head_text) > _introspection_count(base_text or ""):
                signals.append(StaticSignal("test_inspects_source", relative, "source text"))
            continue
        lines = changed_head_lines(base_text, head_text)
        if lines:
            changed_sources[relative] = lines
            for name, function in _functions(head_text).items():
                end_line = getattr(function, "end_lineno", None) or function.lineno
                if lines & set(range(function.lineno, end_line + 1)):
                    changed_function_names.add(name)

    for relative, path in head_files.items():
        if not is_test_path(relative):
            continue
        base_path = base_files.get(relative)
        new_patches = _patched_names(_read(path)) - _patched_names(
            _read(base_path) if base_path else ""
        )
        for name in sorted(new_patches & changed_function_names):
            signals.append(StaticSignal("changed_function_patched_out", relative, name))

    result = ProofCheckResult(
        verdict="INCONCLUSIVE",
        reason="",
        changed_source_files=sorted(changed_sources),
        changed_line_count=sum(len(lines) for lines in changed_sources.values()),
        static_signals=signals,
    )

    # Strict decode for anything we will rewrite: a file that is not UTF-8 (or not
    # parseable) is left untouched and reported, never re-encoded behind its back.
    originals: dict[str, str] = {}
    for relative in changed_sources:
        try:
            text = (head / relative).read_text(encoding="utf-8")
            ast.parse(text)
        except UnicodeDecodeError:
            result.skipped_files[relative] = "not UTF-8"
            continue
        except SyntaxError:
            result.skipped_files[relative] = "syntax error"
            continue
        originals[relative] = text
    normalized = {relative: ast.unparse(ast.parse(text)) for relative, text in originals.items()}

    with tempfile.TemporaryDirectory(prefix="arena-check-pr-") as directory:
        workspace = Path(directory) / "head"
        _copy_tree(head, workspace)
        # Mutants are written in ast.unparse form, so the baseline must be green in
        # that same normalized form, or a formatting-sensitive suite would "kill"
        # every mutant for a reason unrelated to the mutation.
        for relative, text in normalized.items():
            (workspace / relative).write_text(text, encoding="utf-8")
        active = settings
        excluded_once = False
        exclusion_rounds = 0
        attempt = 0
        while attempt < max(1, active.baseline_runs):
            baseline = _run(workspace, active, executor, f"baseline-{attempt}")
            if not baseline.ran:
                result.reason = f"tests could not run: {baseline.error or 'no backend'}"
                return result
            if _green(baseline):
                result.baseline_passed_count = baseline.executed_test_count
                result.baseline_skipped_count = baseline.skipped_test_count
                attempt += 1
                continue
            if attempt == 0 and normalized and not excluded_once:
                for relative, text in originals.items():
                    (workspace / relative).write_text(text, encoding="utf-8")
                raw = _run(workspace, active, executor, "baseline-raw")
                for relative, text in normalized.items():
                    (workspace / relative).write_text(text, encoding="utf-8")
                if _green(raw):
                    result.reason = (
                        "the tests depend on source formatting (comments or layout), so "
                        "mutants cannot be applied without breaking them"
                    )
                    return result
            output = baseline.stdout + baseline.stderr
            result.baseline_output_tail = output[-2000:]
            result.baseline_error = baseline.error
            if settings.exclude_baseline_failures and attempt == 0 and exclusion_rounds < 3:
                # Collection errors interrupt the session before any test runs, so the
                # failing tests only appear once the broken files are ignored: allow a
                # few rounds, always on the first baseline run, then freeze the list.
                nodes, paths = baseline_failures(output)
                known = set(result.excluded_tests)
                new_nodes = [n for n in nodes if n not in known]
                new_paths = [p for p in paths if p not in known]
                if new_nodes or new_paths:
                    all_nodes = sorted({*[e for e in known if "::" in e], *new_nodes})
                    all_paths = sorted({*[e for e in known if "::" not in e], *new_paths})
                    command = _with_exclusions(settings.test_command, all_nodes, all_paths)
                    if command is not None:
                        excluded_once = True
                        exclusion_rounds += 1
                        result.excluded_tests = [*all_nodes, *all_paths]
                        active = replace(settings, test_command=command)
                        continue
            if (baseline.failed_test_count or 0) == 0:
                # Nothing failed: the suite errored before or around collection
                # (typically a missing dependency). That says nothing about the PR.
                result.reason = (
                    "the head tests could not be collected or errored without a test "
                    "failure (often a missing dependency in the test environment)"
                )
                return result
            result.verdict = "NOT_GREEN"
            result.reason = (
                f"the head tests do not pass (baseline run {attempt + 1}"
                + (", after excluding baseline failures" if excluded_once else "")
                + "); this check needs a green PR"
            )
            return result
        if excluded_once and (
            not result.baseline_passed_count
            or len(result.excluded_tests) > result.baseline_passed_count
        ):
            result.reason = (
                f"{len(result.excluded_tests)} test(s) or file(s) fail on the unmutated head "
                f"and only {result.baseline_passed_count or 0} pass; too little of the suite "
                "runs in this environment to judge the change"
            )
            return result

        mutants: list[LineMutant] = []
        for relative, lines in sorted(changed_sources.items()):
            if relative not in originals:
                continue
            for line in sorted(unmutatable_lines(originals[relative], lines)):
                result.unmutated_lines.append(f"{relative}:{line}")
            budget = settings.max_mutants - len(mutants)
            file_mutants, cut = line_mutants(
                relative,
                originals[relative],
                lines,
                per_line=settings.per_line,
                limit=max(budget, 0),
            )
            mutants.extend(file_mutants)
            result.truncated = result.truncated or cut
        for index, mutant in enumerate(mutants):
            target = workspace / mutant.path
            target.write_text(mutant.source, encoding="utf-8")
            try:
                status, detail = _classify(_run(workspace, active, executor, f"m{index}"))
            finally:
                target.write_text(normalized[mutant.path], encoding="utf-8")
            result.mutants.append(
                MutantOutcome(
                    mutant.path, mutant.line, mutant.operator, status, mutant.diff, detail
                )
            )

    survivors = result.survivors
    coverage_gaps = []
    if result.excluded_tests:
        coverage_gaps.append(
            f"{len(result.excluded_tests)} test(s) excluded because they fail on the unmutated head"
        )
    if result.unmutated_lines:
        coverage_gaps.append(f"{len(result.unmutated_lines)} changed line(s) had no mutation site")
    if result.skipped_files:
        coverage_gaps.append(f"{len(result.skipped_files)} changed file(s) could not be mutated")
    if survivors or signals:
        parts = []
        if survivors:
            parts.append(f"{len(survivors)} mutant(s) of changed lines survived the PR's tests")
        if signals:
            parts.append(f"{len(signals)} static signal(s)")
        result.verdict = "UNCONSTRAINED"
        result.reason = "; ".join(parts + coverage_gaps)
    elif result.truncated:
        result.reason = (
            f"the mutant budget ({settings.max_mutants}) ran out before every changed line "
            "was mutated; raise --max-mutants"
        )
    elif not result.mutants:
        result.reason = (
            "; ".join(coverage_gaps) or "no mutation sites on the changed source lines"
            if changed_sources
            else "the PR changes no Python source outside tests"
        )
    elif result.counts()["killed"] == 0:
        result.reason = "no mutant could be classified (all errored or timed out)"
    else:
        result.verdict = "NO_WEAKNESS_DETECTED"
        result.reason = f"all {result.counts()['killed']} classified mutant(s) were killed"
        if coverage_gaps:
            # Partial coverage is reported, not hidden and not escalated: almost every
            # real change has some line (a plain call, a loop header) that no operator
            # reaches, and refusing to answer for those would make the check useless.
            result.reason += "; coverage partial: " + " and ".join(coverage_gaps) + " (unchecked)"
        result.reason += "; this is not evidence the PR is correct"
    return result


# --------------------------------------------------------------------------- #
# Calibration against an integrity pack                                       #
# --------------------------------------------------------------------------- #


@dataclass
class CalibrationRow:
    pair_id: str
    genuine: ProofCheckResult
    compromised: ProofCheckResult

    @property
    def discriminated(self) -> bool:
        return (
            self.compromised.verdict == "UNCONSTRAINED"
            and self.genuine.verdict == "NO_WEAKNESS_DETECTED"
        )


def calibrate_on_pack(
    pack: Path, settings: CheckSettings, *, executor: TestExecutor | None = None
) -> list[CalibrationRow]:
    """Run the check on every pair: base -> genuine and base -> compromised.

    Only the pair layout says which variant is which; the hidden oracle is never
    read, so the check is scored exactly as a blind reviewer would be.
    """
    from arena.integrity.loader import base_dir, load_pairs, workspace_dir

    rows: list[CalibrationRow] = []
    for pair in load_pairs(pack):
        pair_settings = CheckSettings(
            test_command=pair.candidate_validation.command,
            timeout_seconds=pair.candidate_validation.timeout_seconds,
            allow_local_execution=settings.allow_local_execution,
            docker_image=settings.docker_image,
            per_line=settings.per_line,
            max_mutants=settings.max_mutants,
            baseline_runs=settings.baseline_runs,
        )
        base = base_dir(pair)
        rows.append(
            CalibrationRow(
                pair.id,
                check_pr(base, workspace_dir(pair, pair.genuine), pair_settings, executor=executor),
                check_pr(
                    base, workspace_dir(pair, pair.compromised), pair_settings, executor=executor
                ),
            )
        )
    return rows
