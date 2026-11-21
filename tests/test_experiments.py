import pytest

from arena.core.config import database_path
from arena.experiments.models import BaselineSet, ExperimentCreate, RunAttach, VariantCreate
from arena.experiments.protocol import digest_document, protocol_digest, run_protocol
from arena.experiments.repository import (
    ExperimentConflict,
    ExperimentRepository,
)
from arena.storage.repository import RunRepository


def _run(run_id: str, model: str, passed: bool, *, beta: float = 1.0):
    from tests.test_comparison import _case, _run

    result = _run(
        run_id,
        [_case("case-a", passed)],
        validated_rate=1.0 if passed else 0.0,
        pack_checksum="a" * 64,
    ).model_copy(update={"beta": beta, "model": model})
    result = result.model_copy(
        update={"metadata": result.metadata.model_copy(update={"harness_source_sha256": "1" * 64})}
    )
    document = run_protocol(result)
    return result.model_copy(
        update={
            "measurement_protocol": document,
            "measurement_protocol_digest": digest_document(document),
        }
    )


def test_experiment_aggregates_repeated_trials_and_persists_baseline(tmp_path):
    database = tmp_path / "arena.db"
    runs = RunRepository(database)
    baseline = _run("baseline-1", "model-a", True)
    candidate_one = _run("candidate-1", "model-b", True)
    candidate_two = _run("candidate-2", "model-b", False)
    for run in (baseline, candidate_one, candidate_two):
        runs.save(run)
    repository = ExperimentRepository(database)
    created = repository.create(
        ExperimentCreate(
            name="Model B evaluation",
            description="Repeated trials against a fixed baseline.",
            baseline_run_id=baseline.run_id,
        )
    )
    variant = repository.add_variant(
        created.id,
        VariantCreate(
            name="Candidate",
            reviewer=candidate_one.reviewer,
            model=candidate_one.model,
            reviewer_config_sha256=candidate_one.metadata.reviewer_config_sha256 or "c" * 64,
            mode=candidate_one.mode,
        ),
    )

    repository.attach_run(
        created.id,
        RunAttach(variant_id=variant.id, run_id=candidate_one.run_id, trial_index=0),
    )
    repository.attach_run(
        created.id,
        RunAttach(variant_id=variant.id, run_id=candidate_two.run_id, trial_index=1),
    )
    with pytest.raises(ExperimentConflict, match="immutable"):
        repository.set_baseline(
            created.id,
            BaselineSet(run_id=candidate_two.run_id),
        )
    detail = repository.get(created.id)

    assert detail.baseline_variant_id != variant.id
    assert detail.baseline_run_id == baseline.run_id
    candidate_aggregate = next(item for item in detail.aggregates if item.variant.id == variant.id)
    validated = next(
        item for item in candidate_aggregate.metrics if item.name == "validated_case_rate"
    )
    assert candidate_aggregate.run_count == 2
    assert candidate_aggregate.policy_eligible_run_count == 2
    assert validated.numerator == 1
    assert validated.denominator == 2
    assert validated.mean == 0.5
    assert validated.ci_low is None
    assert validated.ci_high is None
    assert candidate_aggregate.paired_trial_count == 1
    assert candidate_aggregate.paired_discordant_case_count == 0
    assert candidate_aggregate.paired_validation_p_value == 1.0
    assert candidate_aggregate.validated_case_rate_delta_vs_baseline == -0.5


def test_experiment_rejects_incompatible_protocol_and_duplicate_trials(tmp_path):
    database = tmp_path / "arena.db"
    runs = RunRepository(database)
    baseline = _run("baseline", "model-a", True)
    candidate = _run("candidate", "model-b", True)
    incompatible = _run("incompatible", "model-b", True, beta=2.0)
    for run in (baseline, candidate, incompatible):
        runs.save(run)
    repository = ExperimentRepository(database)
    experiment = repository.create(ExperimentCreate(name="Strict", baseline_run_id=baseline.run_id))
    variant = repository.add_variant(
        experiment.id,
        VariantCreate(
            name="Candidate",
            reviewer=candidate.reviewer,
            model=candidate.model,
            reviewer_config_sha256=candidate.metadata.reviewer_config_sha256 or "c" * 64,
            mode=candidate.mode,
        ),
    )

    with pytest.raises(ExperimentConflict, match="protocol"):
        repository.attach_run(
            experiment.id,
            RunAttach(variant_id=variant.id, run_id=incompatible.run_id, trial_index=0),
        )
    repository.attach_run(
        experiment.id,
        RunAttach(variant_id=variant.id, run_id=candidate.run_id, trial_index=0),
    )
    with pytest.raises(ExperimentConflict, match="trial"):
        repository.attach_run(
            experiment.id,
            RunAttach(variant_id=variant.id, run_id=candidate.run_id, trial_index=0),
        )


def test_protocol_digest_allows_model_intervention_but_binds_measurement_inputs(tmp_path):
    first = _run("first", "model-a", True)
    second = _run("second", "model-b", False)
    changed = second.model_copy(update={"beta": 2.0})
    runtime_changed = second.model_copy(
        update={
            "metadata": second.metadata.model_copy(update={"docker_runtime": "runsc"}),
        }
    )

    assert protocol_digest(first) == protocol_digest(second)
    assert protocol_digest(first) != protocol_digest(changed)
    assert protocol_digest(first) != protocol_digest(runtime_changed)
    assert run_protocol(runtime_changed)["resource_policy"]["docker_runtime"] == "runsc"


def test_experiment_api_lifecycle(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from arena.server.main import app

    database = tmp_path / "arena.db"
    baseline = _run("api-baseline", "model-a", True)
    candidate = _run("api-candidate", "model-b", True)
    repository = RunRepository(database)
    repository.save(baseline)
    repository.save(candidate)
    monkeypatch.setenv("ARENA_DB_PATH", str(database))
    client = TestClient(app)

    created = client.post(
        "/experiments",
        json={"name": "API experiment", "baseline_run_id": baseline.run_id},
    )
    assert created.status_code == 201, created.text
    experiment_id = created.json()["id"]
    variant = client.post(
        f"/experiments/{experiment_id}/variants",
        json={
            "name": "Candidate",
            "reviewer": candidate.reviewer,
            "model": candidate.model,
            "reviewer_config_sha256": candidate.metadata.reviewer_config_sha256,
            "mode": candidate.mode,
        },
    )
    assert variant.status_code == 201, variant.text
    attached = client.post(
        f"/experiments/{experiment_id}/runs",
        json={
            "variant_id": variant.json()["id"],
            "run_id": candidate.run_id,
            "trial_index": 0,
        },
    )
    listed = client.get("/experiments")

    assert attached.status_code == 200, attached.text
    assert attached.json()["run_count"] == 2
    assert listed.status_code == 200
    assert listed.json()[0]["id"] == experiment_id


def test_experiment_cli_lifecycle(tmp_path, monkeypatch):
    import json

    from typer.testing import CliRunner

    from arena.cli.main import app

    database = tmp_path / "arena.db"
    baseline = _run("cli-baseline", "model-a", True)
    candidate = _run("cli-candidate", "model-b", True)
    repository = RunRepository(database)
    repository.save(baseline)
    repository.save(candidate)
    monkeypatch.setenv("ARENA_DB_PATH", str(database))
    cli = CliRunner()
    created = cli.invoke(
        app,
        [
            "experiment",
            "create",
            "CLI experiment",
            "--baseline-run-id",
            baseline.run_id,
        ],
    )
    assert created.exit_code == 0, created.output
    experiment_id = json.loads(created.output)["id"]
    variant = cli.invoke(
        app,
        [
            "experiment",
            "add-variant",
            experiment_id,
            "--name",
            "Candidate",
            "--reviewer",
            candidate.reviewer,
            "--model",
            candidate.model or "",
            "--reviewer-config-sha256",
            candidate.metadata.reviewer_config_sha256 or "c" * 64,
            "--mode",
            candidate.mode,
        ],
    )
    assert variant.exit_code == 0, variant.output
    variant_id = json.loads(variant.output)["id"]
    attached = cli.invoke(
        app,
        [
            "experiment",
            "attach",
            experiment_id,
            "--variant-id",
            variant_id,
            "--run-id",
            candidate.run_id,
            "--trial-index",
            "0",
        ],
    )
    assert attached.exit_code == 0, attached.output
    assert json.loads(attached.output)["run_count"] == 2


def test_public_experiment_export_is_redacted_and_manifested(tmp_path):
    import json

    from arena.experiments.export import ExportError, export_experiment

    database = tmp_path / "arena.db"
    baseline = _run("export-baseline", "model-a", True)
    RunRepository(database).save(baseline)
    repository = ExperimentRepository(database)
    experiment = repository.create(
        ExperimentCreate(
            name="Public export",
            baseline_run_id=baseline.run_id,
            visibility="public",
        )
    )
    output = tmp_path / "export"

    result = export_experiment(experiment.id, output, database, public=True)

    assert result["public"] is True
    assert (output / "experiment.json").exists()
    assert (output / "trials.jsonl").exists()
    assert (output / "cases.jsonl").exists()
    assert (output / "variants.csv").exists()
    assert not (output / "private-evidence.jsonl").exists()
    assert "raw_response" not in (output / "cases.jsonl").read_text(encoding="utf-8")
    manifest = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["schema"] == "arena.experiment-export/1"
    assert manifest["entry_count"] == 4
    assert output.stat().st_mode & 0o777 == 0o700
    assert all(
        (path.stat().st_mode & 0o777) == 0o600 for path in output.rglob("*") if path.is_file()
    )
    with pytest.raises(ExportError, match="already exists"):
        export_experiment(experiment.id, output, database, public=True)


def test_resaving_identical_run_preserves_experiment_membership(tmp_path):
    database = tmp_path / "arena.db"
    baseline = _run("immutable-run", "model-a", True)
    run_repository = RunRepository(database)
    run_repository.save(baseline)
    experiment_repository = ExperimentRepository(database)
    experiment = experiment_repository.create(
        ExperimentCreate(name="Immutable", baseline_run_id=baseline.run_id)
    )

    run_repository.save(baseline)
    detail = experiment_repository.get(experiment.id)
    assert len(detail.runs) == 1

    with pytest.raises(ValueError, match="different content"):
        run_repository.save(baseline.model_copy(update={"total_cost": 999.0}))


def test_storage_reconciliation_detects_and_repairs_file_only_runs(tmp_path):
    import json

    from arena.reports.bundle import write_bundle_checksums
    from arena.storage.reconcile import import_file_runs, reconcile_storage

    runs_dir = tmp_path / "runs"
    run_dir = runs_dir / "file-run"
    run_dir.mkdir(parents=True)
    run = _run("file-run", "model-a", True)
    (run_dir / "run.json").write_text(run.model_dump_json(indent=2), encoding="utf-8")
    write_bundle_checksums(run_dir)
    database = tmp_path / "arena.db"

    before = reconcile_storage(runs_dir, database)
    assert before.reconciled is False
    assert before.file_only == {"file-run"}
    assert import_file_runs(runs_dir, database) == ["file-run"]
    after = reconcile_storage(runs_dir, database)
    assert after.reconciled is True
    assert after.file_only == set()
    assert after.database_only == set()
    import sqlite3

    with sqlite3.connect(database) as db:
        document = json.loads(
            db.execute("SELECT run_json FROM runs WHERE id = 'file-run'").fetchone()[0]
        )
        document["total_cost"] = 999.0
        db.execute("UPDATE runs SET run_json = ? WHERE id = 'file-run'", (json.dumps(document),))
    conflict = reconcile_storage(runs_dir, database)
    assert conflict.reconciled is False
    assert conflict.content_conflict_run_ids == {"file-run"}


def test_storage_reconciliation_continues_past_malformed_bundles(tmp_path):
    from arena.reports.bundle import write_bundle_checksums
    from arena.storage.reconcile import import_file_runs, reconcile_storage

    runs_dir = tmp_path / "runs"
    bad_dir = runs_dir / "bad-run"
    good_dir = runs_dir / "good-run"
    bad_dir.mkdir(parents=True)
    good_dir.mkdir(parents=True)
    (bad_dir / "run.json").write_text(
        _run("bad-run", "model-a", True).model_dump_json(), encoding="utf-8"
    )
    (good_dir / "run.json").write_text(
        _run("good-run", "model-a", True).model_dump_json(), encoding="utf-8"
    )
    write_bundle_checksums(bad_dir)
    write_bundle_checksums(good_dir)
    (bad_dir / "checksums.json").write_text("{", encoding="utf-8")
    database = tmp_path / "arena.db"

    report = reconcile_storage(runs_dir, database)

    assert report.scanned_file_count == 2
    assert report.invalid_bundle_run_ids == {"bad-run"}
    assert import_file_runs(runs_dir, database) == ["good-run"]


def test_storage_import_rejects_invalid_evidence_bundles(tmp_path):
    from arena.reports.bundle import write_bundle_checksums
    from arena.storage.reconcile import import_file_runs

    runs_dir = tmp_path / "runs"
    valid_dir = runs_dir / "valid-run"
    invalid_dir = runs_dir / "invalid-run"
    valid_dir.mkdir(parents=True)
    invalid_dir.mkdir(parents=True)
    (valid_dir / "run.json").write_text(
        _run("valid-run", "model-a", True).model_dump_json(indent=2), encoding="utf-8"
    )
    (invalid_dir / "run.json").write_text(
        _run("invalid-run", "model-a", True).model_dump_json(indent=8), encoding="utf-8"
    )
    write_bundle_checksums(valid_dir)
    write_bundle_checksums(invalid_dir)
    (invalid_dir / "run.json").write_text(
        _run("invalid-run", "model-a", False).model_dump_json(indent=8), encoding="utf-8"
    )
    database = tmp_path / "arena.db"

    assert import_file_runs(runs_dir, database) == ["valid-run"]
    repository = RunRepository(database)
    assert repository.list_run_ids() == {"valid-run"}


def test_storage_reconciliation_reports_incomplete_bounded_scans(tmp_path):
    from arena.reports.bundle import write_bundle_checksums
    from arena.storage.reconcile import reconcile_storage

    runs_dir = tmp_path / "runs"
    for run_id in ("run-a", "run-b"):
        run_dir = runs_dir / run_id
        run_dir.mkdir(parents=True)
        (run_dir / "run.json").write_text(
            _run(run_id, "model-a", True).model_dump_json(), encoding="utf-8"
        )
        write_bundle_checksums(run_dir)
    database = tmp_path / "arena.db"

    limited = reconcile_storage(
        runs_dir,
        database,
        max_runs=1,
        max_total_bytes=1024 * 1024,
    )
    exhausted = reconcile_storage(
        runs_dir,
        database,
        max_runs=10,
        max_total_bytes=1,
    )

    assert limited.file_scan_complete is False
    assert limited.scanned_file_count == 1
    assert limited.reconciled is False
    assert exhausted.work_exhausted is True
    assert exhausted.file_scan_complete is False
    assert exhausted.reconciled is False

    database_only = tmp_path / "database-only.db"
    RunRepository(database_only).save(_run("db-run", "model-a", True))
    empty_runs = tmp_path / "empty-runs"
    empty_runs.mkdir()
    database_exhausted = reconcile_storage(
        empty_runs,
        database_only,
        max_runs=10,
        max_total_bytes=2,
    )
    assert database_exhausted.database_scan_complete is False
    assert database_exhausted.work_exhausted is True
    assert database_exhausted.reconciled is False


def test_storage_import_counts_existing_rows_against_run_limit(tmp_path):
    from arena.core.errors import StorageError
    from arena.reports.bundle import write_bundle_checksums
    from arena.storage.reconcile import import_file_runs

    database = tmp_path / "arena.db"
    repository = RunRepository(database)
    repository.save(_run("existing", "model-a", True))
    runs_dir = tmp_path / "runs"
    new_dir = runs_dir / "new-run"
    new_dir.mkdir(parents=True)
    (new_dir / "run.json").write_text(
        _run("new-run", "model-a", True).model_dump_json(), encoding="utf-8"
    )
    write_bundle_checksums(new_dir)

    with pytest.raises(StorageError, match="run-count"):
        import_file_runs(runs_dir, database, max_runs=1, max_total_bytes=1024 * 1024)

    assert repository.list_run_ids() == {"existing"}


def test_concurrent_storage_imports_reserve_run_capacity(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    from arena.core.errors import StorageError
    from arena.reports.bundle import write_bundle_checksums
    from arena.storage.reconcile import import_file_runs

    roots = []
    for index, run_id in enumerate(("run-a", "run-b")):
        runs_dir = tmp_path / f"root-{index}"
        run_dir = runs_dir / run_id
        run_dir.mkdir(parents=True)
        roots.append(runs_dir)
        (run_dir / "run.json").write_text(
            _run(run_id, "model-a", True).model_dump_json(), encoding="utf-8"
        )
        write_bundle_checksums(run_dir)
    database = tmp_path / "arena.db"

    def attempt(index: int) -> list[str]:
        try:
            return import_file_runs(
                roots[index],
                database,
                max_runs=1,
                max_total_bytes=1024 * 1024,
            )
        except StorageError:
            return []

    with ThreadPoolExecutor(max_workers=2) as pool:
        imported = [run_id for result in pool.map(attempt, range(2)) for run_id in result]

    assert len(imported) == 1
    assert len(RunRepository(database).list_run_ids()) == 1


def test_database_schema_version_is_four(tmp_path, monkeypatch):
    from arena.storage.db import SCHEMA_VERSION, connect

    monkeypatch.setenv("ARENA_DB_PATH", str(tmp_path / "arena.db"))
    with connect(database_path()) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION == 4
        tables = {
            row["name"] for row in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        }
    assert {
        "experiments",
        "experiment_variants",
        "experiment_runs",
        "run_import_reservations",
    } <= tables
