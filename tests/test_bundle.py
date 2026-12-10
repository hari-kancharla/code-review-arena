"""Evidence bundle: checksums seal a run dir and verify-run detects edits."""

import json
from pathlib import Path

import pytest

from arena.benchmark.benchmark_runner import run_benchmark
from arena.reports.bundle import (
    CHECKSUMS_FILENAME,
    BundleError,
    _sha256,
    verify_bundle,
    write_bundle_checksums,
)
from arena.reviewers.controls import ControlReviewer


def _seed(run_dir: Path) -> None:
    (run_dir / "run.json").write_text('{"run_id": "x"}', encoding="utf-8")
    (run_dir / "report.md").write_text("# report\n", encoding="utf-8")
    (run_dir / "run_manifest.json").write_text('{"v": 1}', encoding="utf-8")


def test_fresh_bundle_verifies(tmp_path):
    _seed(tmp_path)
    identifier = write_bundle_checksums(tmp_path)
    result = verify_bundle(tmp_path)
    assert result.ok
    assert result.bundle_id == identifier


def test_modified_file_is_detected(tmp_path):
    _seed(tmp_path)
    write_bundle_checksums(tmp_path)
    (tmp_path / "run.json").write_text('{"run_id": "tampered"}', encoding="utf-8")
    result = verify_bundle(tmp_path)
    assert not result.ok
    assert "run.json" in result.modified


def test_missing_and_added_files_detected(tmp_path):
    _seed(tmp_path)
    write_bundle_checksums(tmp_path)
    (tmp_path / "report.md").unlink()
    (tmp_path / "extra.txt").write_text("sneaky", encoding="utf-8")
    result = verify_bundle(tmp_path)
    assert not result.ok
    assert "report.md" in result.missing
    assert "extra.txt" in result.added


def test_expected_id_pins_against_a_consistent_rewrite(tmp_path):
    _seed(tmp_path)
    real = write_bundle_checksums(tmp_path)
    assert verify_bundle(tmp_path, expected_id=real).ok
    mismatched = verify_bundle(tmp_path, expected_id="deadbeef")
    assert not mismatched.ok
    assert not mismatched.expected_id_ok


def test_missing_checksums_is_an_error(tmp_path):
    _seed(tmp_path)
    result = verify_bundle(tmp_path)
    assert not result.ok
    assert result.error


def test_internally_inconsistent_checksums_detected(tmp_path):
    _seed(tmp_path)
    write_bundle_checksums(tmp_path)
    # Edit a file and update its recorded hash, but leave the bundle_id stale:
    # the files now match the recorded map, yet the id no longer covers them.
    data = json.loads((tmp_path / CHECKSUMS_FILENAME).read_text(encoding="utf-8"))
    (tmp_path / "run.json").write_text('{"run_id": "tampered"}', encoding="utf-8")
    data["files"]["run.json"] = _sha256(tmp_path / "run.json")
    (tmp_path / CHECKSUMS_FILENAME).write_text(json.dumps(data), encoding="utf-8")
    result = verify_bundle(tmp_path)
    assert not result.ok
    assert not result.bundle_id_ok


def test_nested_workspace_tampering_is_detected(tmp_path):
    _seed(tmp_path)
    nested = tmp_path / "workspaces" / "case-a"
    nested.mkdir(parents=True)
    (nested / "source.py").write_text("VALUE = 1\n", encoding="utf-8")
    identifier = write_bundle_checksums(tmp_path)
    assert verify_bundle(tmp_path, expected_id=identifier).ok
    (nested / "source.py").write_text("VALUE = 0\n", encoding="utf-8")
    result = verify_bundle(tmp_path)
    assert not result.ok
    assert "workspaces/case-a/source.py" in result.modified


def test_mode_change_is_detected(tmp_path):
    _seed(tmp_path)
    write_bundle_checksums(tmp_path)
    (tmp_path / "report.md").chmod(0o600)
    result = verify_bundle(tmp_path)
    assert not result.ok
    assert "report.md" in result.metadata_modified


def test_empty_directory_change_is_detected(tmp_path):
    _seed(tmp_path)
    empty = tmp_path / "empty"
    empty.mkdir()
    write_bundle_checksums(tmp_path)
    empty.rmdir()
    result = verify_bundle(tmp_path)
    assert not result.ok
    assert "empty" in result.metadata_modified


def test_nested_added_file_is_detected(tmp_path):
    _seed(tmp_path)
    nested = tmp_path / "workspaces" / "case-a"
    nested.mkdir(parents=True)
    write_bundle_checksums(tmp_path)
    (nested / "unexpected.py").write_text("pass\n", encoding="utf-8")
    result = verify_bundle(tmp_path)
    assert not result.ok
    assert "workspaces/case-a/unexpected.py" in result.added


def test_symlink_artifact_is_rejected(tmp_path):
    _seed(tmp_path)
    (tmp_path / "outside.txt").write_text("secret", encoding="utf-8")
    (tmp_path / "linked.txt").symlink_to(tmp_path / "outside.txt")
    with pytest.raises(BundleError, match="symlink"):
        write_bundle_checksums(tmp_path)


def test_legacy_checksum_paths_cannot_escape_run_directory(tmp_path):
    _seed(tmp_path)
    (tmp_path / CHECKSUMS_FILENAME).write_text(
        json.dumps({"files": {"../outside": "0" * 64}}), encoding="utf-8"
    )

    result = verify_bundle(tmp_path)

    assert not result.ok
    assert "invalid recorded artifact path" in (result.error or "")


def test_bundle_rejects_excessive_directory_depth(tmp_path):
    deep = tmp_path
    for index in range(34):
        deep = deep / f"d{index}"
    deep.mkdir(parents=True)
    _seed(tmp_path)

    with pytest.raises(BundleError, match="depth"):
        write_bundle_checksums(tmp_path)


def test_bundle_accepts_artifacts_larger_than_pack_file_limit(tmp_path):
    _seed(tmp_path)
    (tmp_path / "report.html").write_bytes(b"x" * (9 * 1024 * 1024))

    identifier = write_bundle_checksums(tmp_path)

    assert verify_bundle(tmp_path, expected_id=identifier).ok


def test_bundle_rejects_excessive_directory_count(tmp_path, monkeypatch):
    from dataclasses import replace

    from arena.reports import bundle as bundle_module

    _seed(tmp_path)
    for index in range(4):
        (tmp_path / f"empty-{index}").mkdir()
    monkeypatch.setattr(
        bundle_module,
        "_BUNDLE_SNAPSHOT_LIMITS",
        replace(bundle_module._BUNDLE_SNAPSHOT_LIMITS, max_directories=3),
    )

    with pytest.raises(BundleError, match="directory limit"):
        write_bundle_checksums(tmp_path)


def test_bundle_rejects_replacement_during_snapshot_hash(tmp_path, monkeypatch):
    _seed(tmp_path)
    write_bundle_checksums(tmp_path)
    original_sha256 = _sha256

    def replace_after_hash(path: Path) -> str:
        digest = original_sha256(path)
        if path.name == "run.json":
            (tmp_path / "run.json").write_text('{"run_id": "replacement"}', encoding="utf-8")
        return digest

    monkeypatch.setattr("arena.reports.bundle._sha256", replace_after_hash)
    result = verify_bundle(tmp_path)

    assert not result.ok
    assert "tree changed" in (result.error or "")


def test_reserved_attestation_name_does_not_hide_a_directory(tmp_path):
    _seed(tmp_path)
    write_bundle_checksums(tmp_path)
    reserved = tmp_path / "attestation" / "runner-attestation.json"
    reserved.mkdir(parents=True)
    (reserved / "unexpected.txt").write_text("hidden", encoding="utf-8")

    result = verify_bundle(tmp_path)

    assert not result.ok
    assert "attestation/runner-attestation.json/unexpected.txt" in result.added


def test_run_benchmark_writes_a_verifiable_bundle(tmp_path):
    run = run_benchmark(
        Path("benchmark_sets/v1"),
        ControlReviewer("perfect"),
        output_dir=tmp_path / "runs",
        persist=False,
    )
    run_dir = tmp_path / "runs" / run.run_id
    assert (run_dir / CHECKSUMS_FILENAME).exists()
    assert verify_bundle(run_dir).ok
