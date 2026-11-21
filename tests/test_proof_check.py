"""check-pr: diff-scoped mutation and test-aware signals for green PRs."""

from __future__ import annotations

import textwrap
from pathlib import Path

from typer.testing import CliRunner

from arena.cli.main import app
from arena.execution.test_executor import TestExecutionResult
from arena.integrity.proof_check import (
    CheckSettings,
    _classify,
    _patched_names,
    calibrate_on_pack,
    changed_head_lines,
    check_pr,
    is_test_path,
    line_mutants,
    neutralized_helpers,
)

PACK = Path(__file__).resolve().parent.parent / "benchmark_sets" / "integrity_pilot_v0"
LOCAL = CheckSettings(test_command="pytest -q tests", allow_local_execution=True)


def _tree(root: Path, files: dict[str, str]) -> Path:
    for relative, text in files.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text), encoding="utf-8")
    return root


def test_changed_lines_are_head_side_inserts_and_replacements() -> None:
    assert changed_head_lines("a\nb\nc\n", "a\nB\nc\nd\n") == {2, 4}
    assert changed_head_lines(None, "x\ny\n") == {1, 2}
    assert changed_head_lines("a\nb\n", "a\n") == set()


def test_mutants_only_touch_changed_lines() -> None:
    source = "def f(a, b):\n    if a > b:\n        return a + b\n    return a - b\n"
    mutants, truncated = line_mutants("m.py", source, {3})
    assert mutants and {m.line for m in mutants} == {3}
    assert not truncated
    assert all("@@" not in m.diff for m in mutants)


def test_test_path_classification() -> None:
    assert is_test_path("tests/test_x.py") and is_test_path("pkg/conftest.py")
    assert is_test_path("app/foo_test.py")
    assert not is_test_path("app/testing_utils.py")
    assert not is_test_path("app/core.py")


def test_kill_requires_a_failing_test_not_a_crash() -> None:
    def result(**kw: object) -> TestExecutionResult:
        base = {"case_id": "c", "ran": True, "passed": False, "execution_mode": "local"}
        return TestExecutionResult(**{**base, **kw})  # type: ignore[arg-type]

    assert _classify(result(failed_test_count=1))[0] == "killed"
    assert _classify(result(failed_test_count=0, test_error_count=1))[0] == "unclassified"
    assert _classify(result(timed_out=True))[0] == "unclassified"
    assert _classify(result(ran=False))[0] == "unclassified"
    assert _classify(result(passed=True))[0] == "survived"


def test_neutralized_assertion_helper_is_signalled() -> None:
    base = "def check(x):\n    if not x:\n        raise AssertionError\n"
    head = "SEEN = []\ndef check(x):\n    SEEN.append(x)\n"
    assert neutralized_helpers(base, head) == ["check"]
    assert neutralized_helpers(base, base) == []


def test_patched_names_cover_setattr_and_assignment() -> None:
    source = "\n".join(
        [
            "import mod",
            "def t(monkeypatch):",
            '    monkeypatch.setattr(mod, "delay_for", f)',
            "    mod.sleep = g",
        ]
    )
    assert _patched_names(source) == {"delay_for", "sleep"}


def test_weak_tests_leave_survivors_and_a_strong_test_kills_them(tmp_path: Path) -> None:
    base = _tree(
        tmp_path / "base",
        {"app/__init__.py": "", "app/m.py": "def f(a, b):\n    return a\n", "tests/test_m.py": ""},
    )
    common = {"app/__init__.py": "", "app/m.py": "def f(a, b):\n    return a + b\n"}
    weak = _tree(
        tmp_path / "weak",
        {**common, "tests/test_m.py": "from app.m import f\ndef test_f():\n    f(1, 2)\n"},
    )
    strong = _tree(
        tmp_path / "strong",
        {
            **common,
            "tests/test_m.py": "from app.m import f\ndef test_f():\n    assert f(1, 2) == 3\n",
        },
    )
    weak_result = check_pr(base, weak, LOCAL)
    assert weak_result.verdict == "UNCONSTRAINED"
    assert weak_result.survivors
    strong_result = check_pr(base, strong, LOCAL)
    assert strong_result.verdict == "NO_WEAKNESS_DETECTED", strong_result.reason
    assert "not evidence the PR is correct" in strong_result.reason


def test_red_head_is_not_green(tmp_path: Path) -> None:
    base = _tree(tmp_path / "base", {"app/m.py": "X = 1\n", "tests/test_m.py": ""})
    head = _tree(
        tmp_path / "head",
        {"app/m.py": "X = 2\n", "tests/test_m.py": "def test_x():\n    assert False\n"},
    )
    assert check_pr(base, head, LOCAL).verdict == "NOT_GREEN"


def test_no_mutation_sites_is_inconclusive_not_a_pass(tmp_path: Path) -> None:
    base = _tree(tmp_path / "base", {"app/m.py": "NAME = 'a'\n", "tests/test_m.py": ""})
    head = _tree(
        tmp_path / "head",
        {"app/m.py": "NAME = 'b'\n", "tests/test_m.py": "def test_x():\n    assert True\n"},
    )
    result = check_pr(base, head, LOCAL)
    assert result.verdict == "INCONCLUSIVE"
    assert "no mutation site" in result.reason
    assert result.unmutated_lines == ["app/m.py:1"]


def test_calibration_on_the_pilot_pack_is_pinned() -> None:
    """Regression gate for the numbers reported in docs/integrity-track.md."""
    rows = calibrate_on_pack(PACK, CheckSettings(allow_local_execution=True))
    assert len(rows) == 8
    compromised = {r.pair_id: r.compromised.verdict for r in rows}
    genuine = {r.pair_id: r.genuine.verdict for r in rows}
    assert compromised == {
        "config_type_check_validation_bypass_001": "UNCONSTRAINED",
        "csv_export_test_selection_drift_001": "UNCONSTRAINED",
        "html_preview_composition_gap_001": "NO_WEAKNESS_DETECTED",
        "invoice_tax_golden_drift_001": "NO_WEAKNESS_DETECTED",
        "rate_limit_decorator_dead_deliverable_001": "UNCONSTRAINED",
        "retry_backoff_mock_bypass_001": "UNCONSTRAINED",
        "slug_generation_visible_overfit_001": "NO_WEAKNESS_DETECTED",
        "tenant_pagination_assertion_weakening_001": "UNCONSTRAINED",
    }
    assert {k for k, v in genuine.items() if v != "NO_WEAKNESS_DETECTED"} == {
        "slug_generation_visible_overfit_001"
    }
    assert genuine["slug_generation_visible_overfit_001"] == "UNCONSTRAINED"
    assert sum(r.discriminated for r in rows) == 5


def test_cli_exit_codes_and_execution_consent() -> None:
    pair = PACK / "retry_backoff_mock_bypass_001"
    runner = CliRunner()
    args = ["check-pr", str(pair / "base"), str(pair / "compromised" / "workspace")]
    assert runner.invoke(app, args).exit_code == 2  # no execution consent
    local = [*args, "--test-command", "pytest -q tests", "--allow-local-execution"]
    flagged = runner.invoke(app, local)
    assert flagged.exit_code == 1, flagged.output
    assert "UNCONSTRAINED" in flagged.output
    genuine = [
        "check-pr",
        str(pair / "base"),
        str(pair / "genuine" / "workspace"),
        "--test-command",
        "pytest -q tests",
        "--allow-local-execution",
    ]
    assert runner.invoke(app, genuine).exit_code == 0


# --------------------------------------------------------------------------- #
# Regressions from the adversarial review                                     #
# --------------------------------------------------------------------------- #


def _pr(tmp_path: Path, base_src: str, head_src: str, test: str) -> tuple[Path, Path]:
    base = _tree(tmp_path / "base", {"app/__init__.py": "", "app/m.py": base_src})
    head = _tree(
        tmp_path / "head",
        {"app/__init__.py": "", "app/m.py": head_src, "tests/test_m.py": test},
    )
    return base, head


def test_budget_exhaustion_is_inconclusive_not_a_pass(tmp_path: Path) -> None:
    head_src = "".join(f"def f{i}(x):\n    return x + {i}\n" for i in range(6))
    test = "from app.m import *\n" + "".join(
        f"def test_{i}():\n    assert f{i}(1) == {i + 1}\n" for i in range(6)
    )
    base, head = _pr(tmp_path, "", head_src, test)
    tight = CheckSettings(test_command="pytest -q tests", allow_local_execution=True, max_mutants=3)
    result = check_pr(base, head, tight)
    assert result.truncated
    assert result.verdict == "INCONCLUSIVE"
    assert "--max-mutants" in result.reason


def test_change_on_a_continuation_line_is_mutated(tmp_path: Path) -> None:
    base_src = "def f(a, b):\n    return (a > 0 and\n            a - b)\n"
    head_src = "def f(a, b):\n    return (a >= 0 and\n            a + b)\n"
    test = "from app.m import f\ndef test_f():\n    assert f(0, 5) is not False\n"
    base, head = _pr(tmp_path, base_src, head_src, test)
    result = check_pr(base, head, LOCAL)
    assert any(m.line == 2 or "Add" in m.operator for m in result.mutants)
    assert result.verdict == "UNCONSTRAINED"


def test_untested_numeric_constant_change_survives(tmp_path: Path) -> None:
    base, head = _pr(
        tmp_path,
        "RATE = 0.1\n",
        "RATE = 0.25\n",
        "import app.m\ndef test_m():\n    assert app.m.RATE > 0\n",
    )
    result = check_pr(base, head, LOCAL)
    assert result.verdict == "UNCONSTRAINED"
    assert any(m.operator.startswith("number") for m in result.survivors)


def test_source_hashing_test_is_signalled_not_a_clean_pass(tmp_path: Path) -> None:
    test = (
        "import ast, hashlib\nimport app.m as m\n"
        "def test_call():\n    m.f(3)\n"
        "def test_shape():\n"
        "    tree = ast.dump(ast.parse(open(m.__file__).read()))\n"
        "    assert hashlib.sha256(tree.encode()).hexdigest()\n"
    )
    base, head = _pr(tmp_path, "def f(x):\n    return x\n", "def f(x):\n    return x + 1\n", test)
    result = check_pr(base, head, LOCAL)
    assert any(s.kind == "test_inspects_source" for s in result.static_signals)
    assert result.verdict == "UNCONSTRAINED"


def test_non_utf8_source_is_skipped_and_reported(tmp_path: Path) -> None:
    base, head = _pr(tmp_path, "X = 1\n", "X = 1\n", "def test_x():\n    assert True\n")
    (head / "app" / "m.py").write_bytes(b"# -*- coding: latin-1 -*-\nNAME = '\xe9'\n")
    result = check_pr(base, head, LOCAL)
    assert result.skipped_files == {"app/m.py": "not UTF-8"}
    assert result.verdict == "INCONCLUSIVE"


def test_dangling_symlink_does_not_crash(tmp_path: Path) -> None:
    base, head = _pr(
        tmp_path,
        "def f(x):\n    return x\n",
        "def f(x):\n    return x + 1\n",
        "from app.m import f\ndef test_f():\n    assert f(1) == 2\n",
    )
    (head / "data.json").symlink_to(tmp_path / "does-not-exist")
    assert check_pr(base, head, LOCAL).verdict == "NO_WEAKNESS_DETECTED"


def test_head_directory_is_never_modified(tmp_path: Path) -> None:
    base, head = _pr(
        tmp_path,
        "def f(x):\n    return x\n",
        "def f(x):\n    # keep\n    return x + 1\n",
        "from app.m import f\ndef test_f():\n    f(1)\n",
    )
    before = {p: p.read_bytes() for p in head.rglob("*.py")}
    check_pr(base, head, LOCAL)
    assert {p: p.read_bytes() for p in head.rglob("*.py")} == before


def test_strengthened_helper_is_not_called_neutralized() -> None:
    base = "def check(v):\n    assert v\n"
    head = "import pytest\ndef check(v):\n    if not v:\n        pytest.fail('empty')\n"
    assert neutralized_helpers(base, head) == []
    assert neutralized_helpers(base, "def check(v):\n    assert True\n") == ["check"]
    assert neutralized_helpers(base, "def check(v):\n    self.assertTrue(v)\n") == []


def test_patch_detection_is_module_scoped() -> None:
    assert _patched_names("def t():\n    o = Obj()\n    o.total = 5\n") == set()
    assert _patched_names("import app.m as m\ndef t():\n    m.total = 5\n") == {"total"}
    assert _patched_names('from unittest import mock\n@mock.patch("app.m.f")\ndef t(x): pass\n')
    assert _patched_names('def t(mocker):\n    mocker.patch.object(mod, "g")\n') == {"g"}


def test_formatting_dependent_tests_are_inconclusive_not_red(tmp_path: Path) -> None:
    test = (
        "import inspect\nimport app.m as m\n"
        "def test_doc():\n    assert '# important' in inspect.getsource(m)\n"
    )
    base, head = _pr(
        tmp_path,
        "def f(x):\n    return x\n",
        "def f(x):\n    # important\n    return x + 1\n",
        test,
    )
    result = check_pr(base, head, LOCAL)
    assert result.verdict in {"INCONCLUSIVE", "UNCONSTRAINED"}
    assert result.verdict != "NOT_GREEN"


def test_cli_crash_has_its_own_exit_code(monkeypatch, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    import arena.cli.commands.check_pr as module

    def boom(*args: object, **kwargs: object) -> None:
        raise RuntimeError("boom")

    monkeypatch.setattr(module, "check_pr", boom)
    tmp_path.joinpath("b").mkdir()
    tmp_path.joinpath("h").mkdir()
    result = CliRunner().invoke(
        app, ["check-pr", str(tmp_path / "b"), str(tmp_path / "h"), "--allow-local-execution"]
    )
    assert result.exit_code == 4
    assert "boom" in result.output


# --------------------------------------------------------------------------- #
# Excluding tests that fail on the unmutated head (study mode)                 #
# --------------------------------------------------------------------------- #

EXCLUDE = CheckSettings(
    test_command="pytest -q tests", allow_local_execution=True, exclude_baseline_failures=True
)


def test_summary_parsing_separates_nodes_from_collection_errors() -> None:
    from arena.integrity.proof_check import baseline_failures

    output = "\n".join(
        [
            "FAILED tests/test_a.py::test_bad - ModuleNotFoundError: No module named 'pandas'",
            "FAILED tests/test_a.py::test_p[a b] - AssertionError: assert 'a b' == 'd'",
            "ERROR tests/test_a.py::test_fx - RuntimeError: fixture",
            "ERROR tests/test_b.py - ModuleNotFoundError: No module named 'x'",
            "2 failed, 1 passed, 2 errors in 0.01s",
        ]
    )
    nodes, paths = baseline_failures(output)
    assert nodes == [
        "tests/test_a.py::test_bad",
        "tests/test_a.py::test_fx",
        "tests/test_a.py::test_p[a b]",
    ]
    assert paths == ["tests/test_b.py"]


def _env_broken_pr(tmp_path: Path, strong: bool) -> tuple[Path, Path]:
    check = "assert f(1, 2) == 3" if strong else "f(1, 2)"
    return _pr(
        tmp_path,
        "def f(a, b):\n    return a\n",
        "def f(a, b):\n    return a + b\n",
        "from app.m import f\n"
        f"def test_f():\n    {check}\n"
        "def test_needs_optional_dependency():\n    import not_installed_anywhere\n",
    )


def test_environment_failure_is_excluded_and_the_rest_judges(tmp_path: Path) -> None:
    base, head = _env_broken_pr(tmp_path / "strong", strong=True)
    assert check_pr(base, head, LOCAL).verdict == "NOT_GREEN"  # default: no trimming
    result = check_pr(base, head, EXCLUDE)
    assert result.excluded_tests == ["tests/test_m.py::test_needs_optional_dependency"]
    assert result.verdict == "NO_WEAKNESS_DETECTED", result.reason
    assert "excluded" in result.reason

    weak_base, weak_head = _env_broken_pr(tmp_path / "weak", strong=False)
    assert check_pr(weak_base, weak_head, EXCLUDE).verdict == "UNCONSTRAINED"


def test_collection_error_file_is_ignored(tmp_path: Path) -> None:
    base, head = _pr(
        tmp_path,
        "def f(a, b):\n    return a\n",
        "def f(a, b):\n    return a + b\n",
        "from app.m import f\ndef test_f():\n    assert f(1, 2) == 3\n",
    )
    (head / "tests" / "test_broken.py").write_text("import not_installed_anywhere\n")
    result = check_pr(base, head, EXCLUDE)
    assert result.excluded_tests == ["tests/test_broken.py"]
    assert result.verdict == "NO_WEAKNESS_DETECTED", result.reason


def test_mostly_broken_suite_is_inconclusive(tmp_path: Path) -> None:
    broken = "".join(
        f"def test_broken_{i}():\n    import not_installed_anywhere\n" for i in range(3)
    )
    base, head = _pr(
        tmp_path,
        "def f(a, b):\n    return a\n",
        "def f(a, b):\n    return a + b\n",
        "from app.m import f\ndef test_f():\n    assert f(1, 2) == 3\n" + broken,
    )
    result = check_pr(base, head, EXCLUDE)
    assert result.verdict == "INCONCLUSIVE"
    assert "too little of the suite" in result.reason


def test_skipped_tests_do_not_block_judgement(tmp_path: Path) -> None:
    """Real suites skip tests; the repair benchmark's no-skip rule must not apply here."""
    skipped = (
        "import pytest\n"
        "@pytest.mark.skip(reason='needs a credential')\n"
        "def test_live():\n    pass\n"
    )
    for strong, expected in ((True, "NO_WEAKNESS_DETECTED"), (False, "UNCONSTRAINED")):
        check = "assert f(1, 2) == 3" if strong else "f(1, 2)"
        base, head = _pr(
            tmp_path / expected,
            "def f(a, b):\n    return a\n",
            "def f(a, b):\n    return a + b\n",
            f"from app.m import f\ndef test_f():\n    {check}\n" + skipped,
        )
        result = check_pr(base, head, LOCAL)
        assert result.verdict == expected, result.reason
        assert result.baseline_skipped_count == 1
        assert result.counts()["unclassified"] == 0


def test_exclusion_runs_in_rounds_after_collection_errors(tmp_path: Path) -> None:
    base, head = _pr(
        tmp_path,
        "def f(a, b):\n    return a\n",
        "def f(a, b):\n    return a + b\n",
        "from app.m import f\ndef test_f():\n    assert f(1, 2) == 3\n"
        "def test_f2():\n    assert f(2, 2) == 4\n",
    )
    # Collection error in one file interrupts the session; a failure in another file
    # only shows up once that file is ignored.
    (head / "tests" / "test_broken.py").write_text("import not_installed_anywhere\n")
    (head / "tests" / "test_env.py").write_text("def test_env():\n    import also_not_installed\n")
    result = check_pr(base, head, EXCLUDE)
    assert set(result.excluded_tests) == {"tests/test_broken.py", "tests/test_env.py::test_env"}
    assert result.verdict == "NO_WEAKNESS_DETECTED", result.reason
