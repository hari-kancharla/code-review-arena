"""Harness identity must follow imported code, never the dataset working directory."""

import subprocess
from pathlib import Path

from arena.benchmark import benchmark_runner as runner


def test_harness_commit_and_source_survive_an_unrelated_working_directory(tmp_path, monkeypatch):
    root = Path(runner.__file__).resolve().parents[2]
    expected = subprocess.check_output(
        ["git", "rev-parse", "--short", "HEAD"], cwd=root, text=True
    ).strip()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("ARENA_PROJECT_ROOT", str(tmp_path))
    assert runner._git_commit() == expected
    assert runner._harness_source_sha256() is not None
    assert runner._git_dirty() is not None


def test_harness_source_hash_is_independent_of_dataset_root(tmp_path, monkeypatch):
    root = Path(runner.__file__).resolve().parents[2]
    monkeypatch.chdir(root)
    expected = runner._harness_source_sha256()
    assert expected is not None
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("ARENA_PROJECT_ROOT", str(tmp_path))
    assert runner._harness_source_sha256() == expected
