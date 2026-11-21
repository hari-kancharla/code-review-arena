import json
import os
import shutil
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from typer.testing import CliRunner

from arena.attestation import (
    attest_run,
    generate_runner_key,
    verify_run_attestation,
    write_private_key,
    write_trust_store,
)
from arena.cli.main import app
from arena.core.models import RunResult
from arena.reports.bundle import write_bundle_checksums


def _seed_run(run_dir: Path) -> None:
    from tests.test_comparison import _case, _run

    run = _run("run-1", [_case("case-a", True)], validated_rate=1.0)
    run_dir.mkdir(parents=True)
    (run_dir / "run.json").write_text(run.model_dump_json(indent=2), encoding="utf-8")
    write_bundle_checksums(run_dir)


def _seed_attestation(tmp_path: Path):
    run_dir = tmp_path / "run-1"
    _seed_run(run_dir)
    private_key, trusted_key = generate_runner_key("runner/test-1")
    write_private_key(tmp_path / "runner.key", private_key, "runner/test-1")
    write_trust_store(tmp_path / "trust.json", [trusted_key])
    return run_dir, tmp_path / "runner.key", tmp_path / "trust.json"


def test_pack_release_signature_binds_complete_pack(tmp_path):
    from arena.attestation import generate_publisher_key
    from arena.attestation.pack import attest_pack, verify_pack_release

    pack = tmp_path / "audit_v1"
    shutil.copytree("benchmark_sets/audit_v1", pack)
    private_key, trusted_key = generate_publisher_key("publisher/test-1")
    write_private_key(tmp_path / "publisher.key", private_key, "publisher/test-1")
    write_trust_store(tmp_path / "publisher-trust.json", [trusted_key])
    release = tmp_path / "release.json"
    payload = attest_pack(pack, tmp_path / "publisher.key", release)

    verified = verify_pack_release(pack, release, tmp_path / "publisher-trust.json")

    assert verified.ok
    assert payload.pack_id == "audit_v1"
    (pack / "manifest.yaml").write_text(
        (pack / "manifest.yaml").read_text(encoding="utf-8") + "\n# drift\n",
        encoding="utf-8",
    )
    drifted = verify_pack_release(pack, release, tmp_path / "publisher-trust.json")
    assert not drifted.ok
    assert drifted.reasons == ["release_or_pack_invalid"]
    assert drifted.error == "pack internal checksum is inconsistent"
    with pytest.raises(ValueError, match="outside"):
        attest_pack(pack, tmp_path / "publisher.key", pack / "release.json")


def test_run_rejects_release_metadata_without_the_signed_envelope(tmp_path):
    from arena.benchmark.benchmark_runner import run_benchmark
    from arena.benchmark.pack_hash import pack_checksum
    from arena.core.errors import ValidationError
    from arena.reviewers.controls import ControlReviewer

    pack = tmp_path / "audit_v1"
    shutil.copytree("benchmark_sets/audit_v1", pack)
    with pytest.raises(ValidationError, match="requires its signed envelope"):
        run_benchmark(
            pack,
            ControlReviewer("perfect"),
            output_dir=tmp_path / "runs",
            persist=False,
            expected_pack_sha256=pack_checksum(pack),
            pack_release_statement_sha256="d" * 64,
            pack_release_key_id="publisher/forged",
        )


def test_runner_attestation_verifies_against_external_trust_store(tmp_path):
    run_dir, private_key, trust_store = _seed_attestation(tmp_path)

    statement = attest_run(run_dir, private_key)
    result = verify_run_attestation(run_dir, trust_store)

    assert result.ok
    assert result.assurance == "runner_attested"
    assert result.statement_id == statement.statement_id
    assert result.bundle_id == statement.bundle_id


def test_attestation_is_bound_to_the_served_run_document(tmp_path):
    run_dir, private_key, trust_store = _seed_attestation(tmp_path)
    run = RunResult.model_validate_json((run_dir / "run.json").read_text(encoding="utf-8"))
    served = run.model_copy(update={"total_cost": run.total_cost + 1})
    attest_run(run_dir, private_key, expected_run=run)

    result = verify_run_attestation(run_dir, trust_store, expected_run=served)

    assert not result.ok
    assert "served_run_document_mismatch" in result.reasons


def test_attestation_rejects_a_run_directory_with_a_different_identity(tmp_path):
    run_dir, private_key, _ = _seed_attestation(tmp_path)
    renamed = tmp_path / "renamed-run"
    shutil.copytree(run_dir, renamed)

    with pytest.raises(ValueError, match="directory name"):
        attest_run(renamed, private_key)


def test_pack_release_metadata_is_carried_into_a_completed_run(tmp_path):
    from arena.attestation import generate_publisher_key
    from arena.attestation.pack import attest_pack
    from arena.benchmark.benchmark_runner import run_benchmark
    from arena.reviewers.controls import ControlReviewer

    pack = tmp_path / "audit_v1"
    shutil.copytree("benchmark_sets/audit_v1", pack)
    private_key, trusted_key = generate_publisher_key("publisher/run-test")
    write_private_key(tmp_path / "publisher.key", private_key, "publisher/run-test")
    write_trust_store(tmp_path / "publisher-trust.json", [trusted_key])
    release = tmp_path / "release.json"
    release_payload = attest_pack(pack, tmp_path / "publisher.key", release)
    from arena.attestation.pack import verify_pack_release

    verified = verify_pack_release(pack, release, tmp_path / "publisher-trust.json")
    assert verified.ok
    run = run_benchmark(
        pack,
        ControlReviewer("perfect"),
        output_dir=tmp_path / "runs",
        persist=False,
        expected_pack_sha256=verified.pack_checksum,
        pack_release_statement_sha256=verified.envelope_sha256,
        pack_release_key_id=verified.key_id,
        pack_release_envelope=verified.envelope.model_dump(mode="json", by_alias=True),
        pack_trust_store_path=tmp_path / "publisher-trust.json",
    )

    assert run.metadata.pack_digest_externally_verified is True
    assert run.metadata.pack_release_statement_sha256 == verified.envelope_sha256
    assert run.metadata.pack_release_envelope_sha256 == verified.envelope_sha256
    assert run.metadata.pack_id == release_payload.pack_id
    assert run.metadata.pack_release_key_id == release_payload.key_id
    from arena.attestation.pack import verify_recorded_pack_release

    verified_record = verify_recorded_pack_release(run, tmp_path / "publisher-trust.json")
    assert verified_record.ok

    wrong_identity = run.model_copy(
        update={"metadata": run.metadata.model_copy(update={"pack_id": "different-pack"})}
    )
    rejected = verify_recorded_pack_release(wrong_identity, tmp_path / "publisher-trust.json")
    assert not rejected.ok
    assert "pack_id_mismatch" in rejected.reasons


def test_attestation_fails_after_nested_artifact_tampering(tmp_path):
    run_dir, private_key, trust_store = _seed_attestation(tmp_path)
    nested = run_dir / "workspaces" / "case-a"
    nested.mkdir(parents=True)
    source = nested / "source.py"
    source.write_text("VALUE = 1\n", encoding="utf-8")
    write_bundle_checksums(run_dir)
    attest_run(run_dir, private_key)
    source.write_text("VALUE = 0\n", encoding="utf-8")

    result = verify_run_attestation(run_dir, trust_store)

    assert not result.ok
    assert "artifact_bundle_invalid" in result.reasons


def test_attestation_fails_after_consistent_artifact_rewrite(tmp_path):
    run_dir, private_key, trust_store = _seed_attestation(tmp_path)
    attest_run(run_dir, private_key)
    document = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    document["total_cost"] = 999.0
    (run_dir / "run.json").write_text(json.dumps(document), encoding="utf-8")
    write_bundle_checksums(run_dir)

    result = verify_run_attestation(run_dir, trust_store)

    assert not result.ok
    assert "attested_bundle_mismatch" in result.reasons
    assert "checksums_document_mismatch" in result.reasons


def test_attestation_rejects_a_writable_trust_store(tmp_path):
    run_dir, private_key, trust_store = _seed_attestation(tmp_path)
    attest_run(run_dir, private_key)
    os.chmod(trust_store, 0o666)

    result = verify_run_attestation(run_dir, trust_store)

    assert not result.ok
    assert "writable" in (result.error or "")


def test_attestation_rejects_untrusted_key(tmp_path):
    run_dir, private_key, _ = _seed_attestation(tmp_path)
    _, other_key = generate_runner_key("runner/other")
    write_trust_store(tmp_path / "other-trust.json", [other_key])
    attest_run(run_dir, private_key)

    result = verify_run_attestation(run_dir, tmp_path / "other-trust.json")

    assert not result.ok
    assert result.reasons == ["runner_key_not_trusted"]


def test_attestation_rejects_tampered_signature(tmp_path):
    run_dir, private_key, trust_store = _seed_attestation(tmp_path)
    attest_run(run_dir, private_key)
    path = run_dir / "attestation" / "runner-attestation.json"
    document = json.loads(path.read_text(encoding="utf-8"))
    signature = document["signature"]["value"]
    document["signature"]["value"] = ("A" if signature[0] != "A" else "B") + signature[1:]
    path.write_text(json.dumps(document), encoding="utf-8")

    result = verify_run_attestation(run_dir, trust_store)

    assert not result.ok
    assert "runner_signature_invalid" in result.reasons


def test_attestation_expiry_is_checked_by_verifier_time(tmp_path):
    run_dir, private_key, trust_store = _seed_attestation(tmp_path)
    attest_run(run_dir, private_key)

    result = verify_run_attestation(
        run_dir,
        trust_store,
        now=datetime.now(UTC) + timedelta(days=8),
    )

    assert not result.ok
    assert "attestation_expired_or_future_dated" in result.reasons


def test_attestation_cli_creates_and_verifies_signed_run(tmp_path):
    from tests.test_comparison import _case, _run

    run = _run("run-cli", [_case("case-a", True)], validated_rate=1.0)
    run_dir = tmp_path / run.run_id
    run_dir.mkdir()
    (run_dir / "run.json").write_text(run.model_dump_json(indent=2), encoding="utf-8")
    write_bundle_checksums(run_dir)
    cli = CliRunner()
    keygen = cli.invoke(
        app,
        [
            "attestation-keygen",
            "runner/cli-test",
            "--private-key",
            str(tmp_path / "runner.key"),
            "--trust-store",
            str(tmp_path / "trust.json"),
        ],
    )
    assert keygen.exit_code == 0, keygen.output
    assert (tmp_path / "runner.key").stat().st_mode & 0o077 == 0
    attested = cli.invoke(
        app,
        ["attest-run", str(run_dir), "--private-key", str(tmp_path / "runner.key")],
    )
    assert attested.exit_code == 0, attested.output
    verified = cli.invoke(
        app,
        ["verify-run", str(run_dir), "--trust-store", str(tmp_path / "trust.json")],
    )
    assert verified.exit_code == 0, verified.output
    assert "RUNNER-ATTESTED" in verified.output
    assert "official_verified=false" in verified.output


def test_api_surfaces_verified_runner_assurance_from_external_trust_store(
    tmp_path,
    monkeypatch,
):
    from fastapi.testclient import TestClient

    from arena.server.main import app
    from arena.storage.repository import RunRepository
    from tests.test_comparison import _case, _run

    run = _run("api-run", [_case("case-a", True)], validated_rate=1.0)
    other = _run("api-other", [_case("case-a", False)], validated_rate=0.0)
    other = other.model_copy(update={"reviewer": "control:other", "model": "model-v2"})
    runs_dir = tmp_path / "runs"
    run_dir = runs_dir / run.run_id
    run_dir.mkdir(parents=True)
    (run_dir / "run.json").write_text(run.model_dump_json(indent=2), encoding="utf-8")
    write_bundle_checksums(run_dir)
    private_key, trusted_key = generate_runner_key("runner/api-test")
    write_private_key(tmp_path / "runner.key", private_key, "runner/api-test")
    write_trust_store(tmp_path / "trust.json", [trusted_key])
    attest_run(run_dir, tmp_path / "runner.key")
    database = tmp_path / "arena.db"
    repository = RunRepository(database)
    repository.save(run)
    repository.save(other)
    monkeypatch.setenv("ARENA_RUNS_DIR", str(runs_dir))
    monkeypatch.setenv("ARENA_DB_PATH", str(database))
    monkeypatch.setenv("ARENA_ATTESTATION_TRUST_STORE", str(tmp_path / "trust.json"))
    client = TestClient(app)

    detail = client.get(f"/runs/{run.run_id}")
    comparison = client.get(
        "/runs/compare", params={"baseline": run.run_id, "candidate": other.run_id}
    )
    listing = client.get("/runs", params={"include_attestation": True})
    leaderboard = client.get(
        "/leaderboard", params={"include_unverified": True, "include_attestation": True}
    )

    assert detail.status_code == 200
    assert detail.json()["comparability"]["assurance"] == "runner_attested"
    assert detail.json()["comparability"]["attestation"]["ok"] is True
    import sqlite3

    with sqlite3.connect(database) as db:
        altered = json.loads(
            db.execute("SELECT run_json FROM runs WHERE id = ?", (run.run_id,)).fetchone()[0]
        )
        altered["total_cost"] = 999.0
        db.execute(
            "UPDATE runs SET run_json = ? WHERE id = ?",
            (json.dumps(altered), run.run_id),
        )
    rebound = client.get(f"/runs/{run.run_id}")
    assert rebound.json()["comparability"]["assurance"] == "self_reported"
    assert rebound.json()["comparability"]["attestation"]["ok"] is False
    assert (
        "served_run_document_mismatch" in rebound.json()["comparability"]["attestation"]["reasons"]
    )
    assert comparison.status_code == 200
    assert comparison.json()["baseline"]["trust"]["assurance"] == "runner_attested"
    assert comparison.json()["candidate"]["trust"]["assurance"] == "self_reported"
    run_listing = next(item for item in listing.json() if item["id"] == run.run_id)
    assert run_listing["attestation"]["ok"] is True
    assert run_listing["comparability"]["assurance"] == "runner_attested"
    assert any(row.get("attestation", {}).get("ok") is True for row in leaderboard.json())


def test_unsigned_run_remains_self_reported(tmp_path):
    run_dir = tmp_path / "run"
    _seed_run(run_dir)
    private_key, trusted_key = generate_runner_key("runner/test-1")
    write_private_key(tmp_path / "runner.key", private_key, "runner/test-1")
    write_trust_store(tmp_path / "trust.json", [trusted_key])

    result = verify_run_attestation(run_dir, tmp_path / "trust.json")

    assert not result.ok
    assert result.assurance == "self_reported"
    assert result.reasons == ["runner_attestation_missing"]
