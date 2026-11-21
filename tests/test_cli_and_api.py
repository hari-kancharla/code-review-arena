import json
import shutil
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from arena.cli.main import app
from arena.core.errors import ValidationError
from arena.server.main import app as server_app
from tests.conftest import pack_case_count

runner = CliRunner()


def _finished_job(client: TestClient, created_response, timeout: float = 600.0) -> dict:
    """Wait for a background run job, generously.

    These jobs execute a whole pack (copy a workspace, apply a patch and run its
    suite, per case). At 180s that is close enough to the real duration
    that a loaded machine tips it over, and the failure looks like a product bug
    rather than a busy laptop. The bound still exists to catch a genuinely stuck
    job; it just no longer races normal execution.
    """
    assert created_response.status_code == 202
    job_id = created_response.json()["job_id"]
    deadline = time.time() + timeout
    while time.time() < deadline:
        job = client.get(f"/runs/jobs/{job_id}").json()
        if job["status"] in {"completed", "failed"}:
            return job
        time.sleep(0.05)
    raise AssertionError("job did not finish in time")


def test_cli_list_and_validate():
    listed = runner.invoke(app, ["list-cases"])
    assert listed.exit_code == 0
    assert "fastapi_auth_bypass" in listed.stdout
    validated = runner.invoke(app, ["validate", "benchmark_sets/v1"])
    assert validated.exit_code == 0


def test_api_health_and_cases():
    client = TestClient(server_app)
    assert client.get("/health").json()["status"] == "ok"
    cases = client.get("/cases").json()
    assert len(cases) == pack_case_count()
    detail = client.get("/cases/fastapi_auth_bypass_001").json()
    assert "pr.diff" not in detail["diff"]
    assert "delete_user" in detail["diff"]
    assert detail["ground_truth"]["primary_bug"]["files"][0]["path"] == "app/routes/admin.py"


def test_write_api_fails_closed_without_configured_token(monkeypatch):
    monkeypatch.delenv("ARENA_API_TOKEN", raising=False)
    monkeypatch.delenv("ARENA_SERVER_ALLOW_UNAUTHENTICATED_WRITES", raising=False)
    response = TestClient(server_app).post(
        "/runs", json={"benchmark_set": "v1", "reviewer": "control:perfect", "mode": "review"}
    )
    assert response.status_code == 503
    assert "ARENA_API_TOKEN" in response.json()["detail"]


def test_api_can_browse_audit_pack_reference_patches():
    client = TestClient(server_app)
    cases = client.get("/cases", params={"benchmark_set": "audit_v1"}).json()
    assert len(cases) == 10
    assert all(case["benchmark_set"] == "audit_v1" for case in cases)
    detail = client.get(
        "/cases/security_fastapi_multitenant_admin_bypass_001",
        params={"benchmark_set": "audit_v1"},
    ).json()
    assert detail["reference_patch"]
    assert detail["benchmark_set"] == "audit_v1"


def test_api_can_browse_audit_v2():
    # The second pack must be reachable through the API, not just the CLI.
    client = TestClient(server_app)
    cases = client.get("/cases", params={"benchmark_set": "audit_v2"}).json()
    assert len(cases) == 10
    assert all(case["benchmark_set"] == "audit_v2" for case in cases)
    detail = client.get("/cases/page_count_ceil_001", params={"benchmark_set": "audit_v2"}).json()
    assert detail["reference_patch"]
    assert detail["benchmark_set"] == "audit_v2"


def test_api_run_trace_contains_dashboard_evidence(monkeypatch, tmp_path):
    monkeypatch.setenv("ARENA_DB_PATH", str(tmp_path / "api.db"))
    monkeypatch.setenv("ARENA_RUNS_DIR", str(tmp_path / "runs"))
    monkeypatch.setenv("ARENA_SERVER_ALLOW_LOCAL_EXECUTION", "1")
    client = TestClient(server_app)
    created = client.post(
        "/runs",
        json={
            "reviewer": "control:false_positive_patch",
            "mode": "full",
            "allow_local_execution": True,
        },
    )
    job = _finished_job(client, created)
    assert job["status"] == "completed"
    run_id = job["run_id"]
    detail = client.get(f"/runs/{run_id}").json()
    assert detail["comparability"]["eligible"] is False
    assert detail["comparability"]["integrity_admissible"] is True
    assert "execution_not_docker" in detail["comparability"]["reasons"]
    assert "pack_digest_not_externally_verified" in detail["comparability"]["reasons"]
    trace = client.get(f"/runs/{run_id}/cases/fastapi_auth_bypass_001").json()
    assert "delete_user" in trace["diff"]
    assert trace["breakdown"]["total"] == 90
    assert trace["ground_truth"]["primary_bug"]["summary"]
    assert trace["patch_applied"] is True
    assert trace["tests_passed"] is True
    assert trace["deterministic_pass"] is False
    # This run executes trusted-local, so it is excluded from the default
    # (verified) leaderboard; opt in to see it.
    leaderboard = client.get("/leaderboard?include_unverified=true").json()
    # The control emits one false positive per case, so this tracks the pack.
    assert leaderboard[0]["false_positives"] == pack_case_count()
    assert leaderboard[0]["deterministic_metrics"]["detection_f_beta"] < 1
    assert leaderboard[0]["deterministic_metrics"]["validated_f_beta"] == 0


def test_api_leaderboard_requires_external_digest(monkeypatch, tmp_path):
    # The API /leaderboard goes through RunRepository.leaderboard, so it must apply
    # the same eligibility policy as the file leaderboard: a Docker run whose pack
    # only matched its own (regenerable) pack.sha256 is not externally verified and
    # must not appear on the default leaderboard.
    from datetime import datetime

    from arena.core.config import database_path
    from arena.core.models import RunMetadata, RunResult
    from arena.storage.repository import RunRepository

    monkeypatch.setenv("ARENA_DB_PATH", str(tmp_path / "api.db"))

    def _docker_run(run_id: str, model: str, *, externally_verified: bool) -> RunResult:
        return RunResult(
            run_id=run_id,
            benchmark_set="v1",
            reviewer="control",
            model=model,
            started_at=datetime.now(),
            completed_at=datetime.now(),
            metadata=RunMetadata(
                prompt_version="v2",
                benchmark_version="v1",
                pack_digest_externally_verified=externally_verified,
                evaluation_scope="full-pack",
                pack_checksum="a" * 64,
                git_dirty=False,
                harness_source_sha256="1" * 64,
                pack_release_statement_sha256="d" * 64 if externally_verified else None,
                pack_release_key_id="publisher/test-1" if externally_verified else None,
                snapshot_manifest_digest="b" * 64,
                snapshot_integrity_verified=True,
                execution_identity_verified=True,
                reviewer_config_sha256="c" * 64,
                reviewer_containerized=False,
                metadata_assisted=False,
                test_assisted=False,
                non_exact_output_used=False,
                reviewer_oracle_reachable=False,
            ),
            case_results=[],
            total_score=0.0,
            schema_version=2,
            run_status="complete",
            execution_backend="docker",
            mode="full",
            bugs_found=0,
            correct_files=0,
            correct_lines=0,
            false_positives=0,
            total_cost=0.0,
            total_latency_ms=0,
        )

    repo = RunRepository(database_path())
    repo.save(_docker_run("internal", "self-consistent", externally_verified=False))
    repo.save(_docker_run("external", "externally-verified", externally_verified=True))

    client = TestClient(server_app)
    default = {row["model"] for row in client.get("/leaderboard").json()}
    assert default == {"externally-verified"}
    both = {row["model"] for row in client.get("/leaderboard?include_unverified=true").json()}
    assert both == {"self-consistent", "externally-verified"}


def test_read_token_protects_ground_truth_routes_when_configured(monkeypatch):
    monkeypatch.setenv("ARENA_READ_API_TOKEN", "read-secret")
    client = TestClient(server_app)
    assert client.get("/health").status_code == 200
    assert client.get("/cases?benchmark_set=v1").status_code == 401
    assert (
        client.get("/cases?benchmark_set=v1", headers={"x-arena-token": "read-secret"}).status_code
        == 200
    )


def test_api_compares_two_saved_runs(monkeypatch):
    from arena.storage.repository import RunRepository
    from tests.test_comparison import _case, _run

    runs = {
        "baseline": _run("baseline", [_case("case-a", False)], validated_rate=0.0),
        "candidate": _run("candidate", [_case("case-a", True)], validated_rate=1.0),
    }
    monkeypatch.setattr(
        RunRepository,
        "get",
        lambda self, run_id, **kwargs: runs.get(run_id),
    )
    client = TestClient(server_app)

    same_run = client.get("/runs/compare", params={"baseline": "baseline", "candidate": "baseline"})
    assert same_run.status_code == 400

    response = client.get(
        "/runs/compare", params={"baseline": "baseline", "candidate": "candidate"}
    )

    assert response.status_code == 200
    assert response.json()["summary"]["improved"] == 1
    assert response.json()["summary"]["regressed"] == 0


def test_api_audit_trace_uses_the_runs_benchmark_pack(monkeypatch, tmp_path):
    monkeypatch.setenv("ARENA_DB_PATH", str(tmp_path / "audit-api.db"))
    monkeypatch.setenv("ARENA_RUNS_DIR", str(tmp_path / "audit-runs"))
    monkeypatch.setenv("ARENA_SERVER_ALLOW_LOCAL_EXECUTION", "1")
    client = TestClient(server_app)
    created = client.post(
        "/runs",
        json={
            # Legacy path form must normalize to the pack name.
            "benchmark_set": "benchmark_sets/audit_v1",
            "reviewer": "reference-patch",
            "mode": "full",
            "allow_local_execution": True,
        },
    )
    job = _finished_job(client, created)
    assert job["status"] == "completed"
    run_id = job["run_id"]
    trace = client.get(f"/runs/{run_id}/cases/security_fastapi_multitenant_admin_bypass_001").json()
    assert "tenant_admin" in trace["diff"]
    assert trace["ground_truth"]["primary_bug"]["summary"]
    assert trace["deterministic_pass"] is True

    import json

    from arena.core.config import database_path
    from arena.storage.db import connect

    with connect(database_path()) as db:
        raw_row = db.execute("SELECT run_json FROM runs WHERE id = ?", (run_id,)).fetchone()
        raw = json.loads(raw_row["run_json"])
        raw["metadata"]["snapshot_manifest_digest"] = None
        db.execute("UPDATE runs SET run_json = ? WHERE id = ?", (json.dumps(raw), run_id))
    stale = client.get(f"/runs/{run_id}/cases/security_fastapi_multitenant_admin_bypass_001").json()
    assert stale["pack_drifted"] is True
    assert "diff" not in stale
    assert "ground_truth" not in stale


def test_api_run_request_can_target_one_case(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from arena.server.routes import runs as runs_route

    captured: dict[str, object] = {}

    class Queue:
        def submit(self, execute):
            captured["execute"] = execute
            return SimpleNamespace(id="job-case", status="queued")

    monkeypatch.setattr(runs_route, "job_queue", lambda: Queue())
    monkeypatch.setattr(
        runs_route,
        "run_benchmark",
        lambda *args, **kwargs: captured.update(kwargs) or SimpleNamespace(run_id="case-run"),
    )
    client = TestClient(server_app)
    response = client.post(
        "/runs",
        json={
            "benchmark_set": "audit_v1",
            "case_id": "security_fastapi_multitenant_admin_bypass_001",
            "reviewer": "control:perfect",
            "mode": "review",
        },
    )

    assert response.status_code == 202
    execute = captured["execute"]
    assert callable(execute)
    execute()
    assert captured["case_id"] == "security_fastapi_multitenant_admin_bypass_001"


def test_api_run_listing_is_paginated(monkeypatch, tmp_path):
    from arena.storage.repository import RunRepository
    from tests.test_comparison import _case, _run

    database = tmp_path / "paginated.db"
    repository = RunRepository(database)
    repository.save(_run("run-a", [_case("case-a", True)], validated_rate=1.0))
    repository.save(_run("run-b", [_case("case-b", False)], validated_rate=0.0))
    monkeypatch.setenv("ARENA_DB_PATH", str(database))
    client = TestClient(server_app)

    first = client.get("/runs", params={"limit": 1, "offset": 0})
    second = client.get("/runs", params={"limit": 1, "offset": 1})
    bounded = client.get(
        "/runs",
        params={"limit": 2, "include_attestation": True, "attestation_limit": 1},
    )
    invalid = client.get("/runs", params={"limit": 0})

    assert first.status_code == 200
    assert len(first.json()) == 1
    assert second.status_code == 200
    assert second.json()[0]["id"] != first.json()[0]["id"]
    assert bounded.status_code == 200
    assert any(item.get("attestation_omitted") is True for item in bounded.json())
    assert invalid.status_code == 422


def test_api_leaderboard_is_paginated_and_bounds_attestation(monkeypatch, tmp_path):
    from arena.storage.repository import RunRepository
    from tests.test_comparison import _case, _run

    database = tmp_path / "leaderboard-page.db"
    repository = RunRepository(database)
    for index in range(3):
        run = _run(f"run-{index}", [_case(f"case-{index}", True)], validated_rate=1.0)
        repository.save(run.model_copy(update={"model": f"model-{index}"}))
    monkeypatch.setenv("ARENA_DB_PATH", str(database))
    client = TestClient(server_app)

    first = client.get(
        "/leaderboard",
        params={
            "include_unverified": True,
            "include_attestation": True,
            "limit": 2,
            "attestation_limit": 1,
        },
    )
    second = client.get(
        "/leaderboard",
        params={"include_unverified": True, "limit": 2, "offset": 2},
    )

    assert first.status_code == 200
    assert len(first.json()) == 2
    assert sum(row.get("attestation_omitted") is True for row in first.json()) == 1
    assert second.status_code == 200
    assert len(second.json()) == 1
    assert second.json()[0]["run_id"] not in {row["run_id"] for row in first.json()}


def test_api_refuses_local_execution_without_server_opt_in(monkeypatch, tmp_path):
    monkeypatch.setenv("ARENA_DB_PATH", str(tmp_path / "gate.db"))
    monkeypatch.delenv("ARENA_SERVER_ALLOW_LOCAL_EXECUTION", raising=False)
    client = TestClient(server_app)
    refused = client.post(
        "/runs",
        json={"reviewer": "control:perfect", "mode": "full", "allow_local_execution": True},
    )
    assert refused.status_code == 403


def test_docker_reviewer_does_not_bypass_local_execution_gate(monkeypatch, tmp_path):
    monkeypatch.setenv("ARENA_DB_PATH", str(tmp_path / "combined-gate.db"))
    monkeypatch.setenv("ARENA_SERVER_ALLOW_DOCKER_EXECUTION", "1")
    monkeypatch.delenv("ARENA_SERVER_ALLOW_LOCAL_EXECUTION", raising=False)
    client = TestClient(server_app)

    refused = client.post(
        "/runs",
        json={
            "benchmark_set": "audit_v1",
            "reviewer": "docker-command",
            "docker_image": "arena-bench:1",
            "command": "python /opt/reviewer.py {case_json}",
            "mode": "full",
            "allow_local_execution": True,
        },
    )

    assert refused.status_code == 403
    assert "ARENA_SERVER_ALLOW_LOCAL_EXECUTION" in refused.json()["detail"]


def test_api_refuses_docker_execution_without_separate_server_opt_in(monkeypatch, tmp_path):
    monkeypatch.setenv("ARENA_DB_PATH", str(tmp_path / "docker-gate.db"))
    monkeypatch.delenv("ARENA_SERVER_ALLOW_DOCKER_EXECUTION", raising=False)
    client = TestClient(server_app)

    refused = client.post(
        "/runs",
        json={
            "benchmark_set": "audit_v1",
            "reviewer": "docker-command",
            "docker_image": "arena-bench:1",
            "command": "python /opt/reviewer.py {case_json}",
            "mode": "review",
        },
    )

    assert refused.status_code == 403
    assert "ARENA_SERVER_ALLOW_DOCKER_EXECUTION" in refused.json()["detail"]


def test_api_docker_admission_pins_the_pack_before_job_execution(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from arena.server.routes import runs as runs_route

    pack_root = tmp_path / "packs"
    pack_root.mkdir()
    pack = pack_root / "audit_v1"
    shutil.copytree("benchmark_sets/audit_v1", pack)
    monkeypatch.setenv("ARENA_BENCHMARK_ROOT", str(pack_root))
    monkeypatch.setenv("ARENA_RUNS_DIR", str(tmp_path / "runs"))
    monkeypatch.setenv("ARENA_DB_PATH", str(tmp_path / "admission.db"))
    submitted: dict[str, object] = {}

    class Queue:
        def submit(self, execute):
            submitted["execute"] = execute
            return SimpleNamespace(id="job-1", status="queued")

    monkeypatch.setattr(runs_route, "job_queue", lambda: Queue())
    client = TestClient(server_app)
    response = client.post(
        "/runs",
        json={"benchmark_set": "audit_v1", "reviewer": "control:perfect", "mode": "review"},
    )
    assert response.status_code == 202
    (pack / "manifest.yaml").chmod(0o755)

    execute = submitted["execute"]
    assert callable(execute)
    with pytest.raises(ValidationError, match="changed after execution admission"):
        execute()


def test_api_accepts_only_a_trusted_signed_pack_release(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from arena.attestation import generate_publisher_key, write_private_key, write_trust_store
    from arena.attestation.pack import attest_pack
    from arena.server.routes import runs as runs_route

    pack_root = tmp_path / "packs"
    pack_root.mkdir()
    pack = pack_root / "audit_v1"
    shutil.copytree("benchmark_sets/audit_v1", pack)
    private_key, trusted_key = generate_publisher_key("publisher/api-test")
    write_private_key(tmp_path / "publisher.key", private_key, "publisher/api-test")
    write_trust_store(tmp_path / "publisher-trust.json", [trusted_key])
    release_payload = attest_pack(pack, tmp_path / "publisher.key", tmp_path / "release.json")
    release_envelope = json.loads((tmp_path / "release.json").read_text(encoding="utf-8"))
    captured: dict[str, object] = {}

    class Queue:
        def submit(self, execute):
            captured["execute"] = execute
            return SimpleNamespace(id="job-release", status="queued")

    monkeypatch.setenv("ARENA_BENCHMARK_ROOT", str(pack_root))
    monkeypatch.setenv("ARENA_PACK_TRUST_STORE", str(tmp_path / "publisher-trust.json"))
    monkeypatch.setattr(runs_route, "job_queue", lambda: Queue())

    def run_benchmark(*args, **kwargs):
        captured["kwargs"] = kwargs
        return SimpleNamespace(run_id="release-run")

    monkeypatch.setattr(runs_route, "run_benchmark", run_benchmark)
    client = TestClient(server_app)
    response = client.post(
        "/runs",
        json={
            "benchmark_set": "audit_v1",
            "reviewer": "control:perfect",
            "mode": "review",
            "pack_release_envelope": release_envelope,
        },
    )
    assert response.status_code == 202
    tampered = json.loads(json.dumps(release_envelope))
    tampered["payload"]["pack_checksum"] = "0" * 64
    refused = client.post(
        "/runs",
        json={
            "benchmark_set": "audit_v1",
            "reviewer": "control:perfect",
            "mode": "review",
            "pack_release_envelope": tampered,
        },
    )
    assert refused.status_code == 400
    execute = captured["execute"]
    assert callable(execute)
    execute()
    kwargs = captured["kwargs"]
    assert isinstance(kwargs, dict)
    assert kwargs["expected_pack_sha256"] == release_payload.pack_checksum
    assert kwargs["admitted_pack_checksum"] == release_payload.pack_checksum
    assert kwargs["admitted_pack_manifest_digest"] == release_payload.snapshot_manifest_digest
    assert kwargs["pack_release_key_id"] == "publisher/api-test"
    assert kwargs["pack_release_envelope"] == release_envelope
    assert kwargs["pack_trust_store_path"] == tmp_path / "publisher-trust.json"


def test_api_refuses_reviewer_command_without_server_opt_in(monkeypatch, tmp_path):
    """A reviewer command is local command execution and needs the same opt-in.

    Token auth is off unless ARENA_API_TOKEN is set, so without this gate an
    unauthenticated POST runs an arbitrary process on the host even though
    allow_local_execution is false.
    """
    monkeypatch.setenv("ARENA_DB_PATH", str(tmp_path / "cmd.db"))
    monkeypatch.delenv("ARENA_SERVER_ALLOW_LOCAL_EXECUTION", raising=False)
    marker = tmp_path / "side-effect.txt"
    client = TestClient(server_app)
    refused = client.post(
        "/runs",
        json={
            "benchmark_set": "audit_v1",
            "reviewer": "custom-command",
            "command": f"sh -c 'echo owned > {marker}' {{case_json}}",
            "mode": "review",
        },
    )
    assert refused.status_code == 403
    assert marker.exists() is False


def test_api_refuses_outbound_reviewer_without_server_opt_in(monkeypatch, tmp_path):
    """openai:/http: reviewers make the SERVER fetch a caller-chosen URL.

    Without the opt-in that is unauthenticated server-side request forgery: the
    caller picks the URL and the server reaches it, which on a cloud host means
    the instance metadata endpoint and on any host means localhost services.
    """
    monkeypatch.setenv("ARENA_DB_PATH", str(tmp_path / "ssrf.db"))
    monkeypatch.delenv("ARENA_SERVER_ALLOW_LOCAL_EXECUTION", raising=False)
    client = TestClient(server_app)
    for spec in (
        "http:http://169.254.169.254/latest/meta-data/",
        "openai:http://127.0.0.1:11434/v1",
    ):
        refused = client.post(
            "/runs",
            json={"benchmark_set": "audit_v1", "reviewer": spec, "mode": "review"},
        )
        assert refused.status_code == 403, spec

    # The in-process built-ins stay usable without the opt-in.
    allowed = client.post(
        "/runs",
        json={"benchmark_set": "audit_v1", "reviewer": "control:perfect", "mode": "review"},
    )
    assert allowed.status_code == 202


def test_api_token_mismatch_with_non_ascii_header_is_401_not_500(monkeypatch, tmp_path):
    """A non-ASCII token header must be rejected, not crash the endpoint.

    secrets.compare_digest refuses non-ASCII str operands, and Starlette decodes
    header bytes as latin-1, so any byte above 0x7F used to raise TypeError and
    surface as a 500 on the one authenticated endpoint.
    """
    monkeypatch.setenv("ARENA_DB_PATH", str(tmp_path / "tok.db"))
    monkeypatch.setenv("ARENA_API_TOKEN", "sekrit")
    client = TestClient(server_app)

    # Raw bytes: httpx refuses to encode a non-ASCII str header, but a real
    # client can put any byte on the wire, and Starlette decodes it as latin-1.
    for headers in (
        {b"X-Arena-Token": b"\xc3\xa9bad"},
        {b"Authorization": b"Bearer \xff\xfe"},
    ):
        rejected = client.post("/runs", json={"reviewer": "control:perfect"}, headers=headers)
        assert rejected.status_code == 401, headers

    # An ASCII mismatch still behaves as before.
    assert (
        client.post(
            "/runs", json={"reviewer": "control:perfect"}, headers={"X-Arena-Token": "wrong"}
        ).status_code
        == 401
    )


def test_token_comparison_accepts_non_ascii_without_raising():
    """The comparison itself must handle non-ASCII on both sides.

    Asserted directly rather than through TestClient: httpx re-encodes byte
    headers as UTF-8, so a specific byte sequence cannot be put on the wire from
    a test, and an operator whose token contains a non-ASCII character would
    otherwise have every request fail with an opaque 500.
    """
    from arena.server.auth import _tokens_match

    assert _tokens_match("tökén", "tökén") is True
    assert _tokens_match("tökén", "sekrit") is False
    assert _tokens_match("ébad", "sekrit") is False


def test_api_can_browse_every_shipped_pack(monkeypatch, tmp_path):
    """Pack browsing must not depend on a hardcoded list.

    A shipped pack was once rejected by the /cases routes with a 422 because
    their Literal predated it: it validated and certified in CI, yet nobody
    could browse it. Enumerate what ships instead of naming packs by hand.
    """
    monkeypatch.setenv("ARENA_DB_PATH", str(tmp_path / "packs.db"))
    client = TestClient(server_app)
    for pack in ("v1", "audit_v1", "audit_v2"):
        listed = client.get("/cases", params={"benchmark_set": pack})
        assert listed.status_code == 200, pack
        assert listed.json(), pack

    # An unknown or path-like pack is still refused.
    assert client.get("/cases", params={"benchmark_set": "nope"}).status_code == 404
    assert client.get("/cases", params={"benchmark_set": "../etc"}).status_code == 404


def test_api_rejects_unknown_benchmark_set_and_reviewer(monkeypatch, tmp_path):
    monkeypatch.setenv("ARENA_DB_PATH", str(tmp_path / "bad.db"))
    client = TestClient(server_app)
    assert client.post("/runs", json={"benchmark_set": "../etc"}).status_code == 400
    assert client.post("/runs", json={"benchmark_set": "missing_pack"}).status_code == 400
    assert client.post("/runs", json={"reviewer": "nonsense"}).status_code == 400


def test_api_forwards_docker_model_and_pinned_digest(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from arena.server.routes import runs as runs_route

    captured: dict[str, object] = {}
    submitted: dict[str, object] = {}

    class Queue:
        def submit(self, execute):
            submitted["execute"] = execute
            return SimpleNamespace(id="job-1", status="queued")

    def create_reviewer(spec, **kwargs):
        captured["spec"] = spec
        captured.update(kwargs)
        return object()

    def run_benchmark(*args, **kwargs):
        captured["run_args"] = args
        captured["run_kwargs"] = kwargs
        return SimpleNamespace(run_id="run-1")

    monkeypatch.setenv("ARENA_SERVER_ALLOW_LOCAL_EXECUTION", "1")
    monkeypatch.setenv("ARENA_SERVER_ALLOW_DOCKER_EXECUTION", "1")
    monkeypatch.setattr(runs_route, "job_queue", lambda: Queue())
    monkeypatch.setattr(runs_route, "create_reviewer", create_reviewer)
    monkeypatch.setattr(runs_route, "run_benchmark", run_benchmark)
    client = TestClient(server_app)
    expected = "a" * 64
    monkeypatch.setenv("ARENA_TRUSTED_PACK_HASHES", expected)

    response = client.post(
        "/runs",
        json={
            "reviewer": "docker-command",
            "command": "python reviewer.py {case_json}",
            "docker_image": "arena-reviewer@sha256:verified",
            "model": "reviewer-v3",
            "expected_pack_sha256": expected,
        },
    )

    assert response.status_code == 202
    assert captured["command"] == "python reviewer.py {case_json}"
    assert captured["docker_image"] == "arena-reviewer@sha256:verified"
    assert captured["model"] == "reviewer-v3"
    submitted["execute"]()
    assert captured["run_kwargs"]["expected_pack_sha256"] == expected


def test_api_rejects_caller_supplied_pack_digest_without_server_allowlist(monkeypatch, tmp_path):
    monkeypatch.setenv("ARENA_DB_PATH", str(tmp_path / "digest.db"))
    monkeypatch.delenv("ARENA_TRUSTED_PACK_HASHES", raising=False)
    client = TestClient(server_app)

    response = client.post(
        "/runs",
        json={"reviewer": "control:perfect", "expected_pack_sha256": "a" * 64},
    )

    assert response.status_code == 400
    assert "server-side digest" in response.json()["detail"]


def test_api_token_required_when_configured(monkeypatch, tmp_path):
    monkeypatch.setenv("ARENA_DB_PATH", str(tmp_path / "auth.db"))
    monkeypatch.setenv("ARENA_RUNS_DIR", str(tmp_path / "auth-runs"))
    monkeypatch.setenv("ARENA_API_TOKEN", "sekrit")
    client = TestClient(server_app)
    denied = client.post("/runs", json={"reviewer": "control:perfect"})
    assert denied.status_code == 401
    accepted = client.post(
        "/runs",
        json={"reviewer": "control:perfect"},
        headers={"X-Arena-Token": "sekrit"},
    )
    job = _finished_job(client, accepted)
    assert job["status"] == "completed"


def test_cli_leaderboard_supports_validated_metric(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    runs_dir = tmp_path / "runs"
    # Pin the runs/db locations like the sibling tests do, so the run writes
    # where the leaderboard reads regardless of how project_root() resolves the
    # working directory during a full-suite run.
    monkeypatch.setenv("ARENA_RUNS_DIR", str(runs_dir))
    monkeypatch.setenv("ARENA_DB_PATH", str(tmp_path / "leaderboard.db"))
    source = Path(__file__).parent.parent / "benchmark_sets" / "v1"
    created = runner.invoke(
        app,
        [
            "run",
            str(source),
            "--reviewer",
            "control:perfect_patch",
            "--mode",
            "full",
            "--allow-local-execution",
        ],
    )
    assert created.exit_code == 0
    assert "Detection: detection_f_beta=1.000" in created.stdout
    assert "validated_f_beta=1.000" in created.stdout
    # The run is trusted-local, so include it explicitly (excluded by default).
    ranked = runner.invoke(
        app,
        [
            "leaderboard",
            str(runs_dir),
            "--metric",
            "validated_f_beta",
            "--beta",
            "1.0",
            "--include-unverified",
        ],
    )
    assert ranked.exit_code == 0
    from arena.reports.leaderboard import leaderboard_rows

    rows = leaderboard_rows(runs_dir, metric="validated_f_beta", beta=1.0, include_unverified=True)
    assert rows
    assert rows[0]["model"] == "perfect_patch"
    assert rows[0]["metric_value"] == 1.0
