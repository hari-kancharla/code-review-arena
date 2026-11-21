from pathlib import Path

from arena.experiments.protocol import digest_document, run_protocol
from arena.experiments.repeated import run_repeated_benchmark


def test_repeated_evaluation_reports_dispersion_without_ranking(monkeypatch):
    from tests.test_comparison import _case, _run

    result = _run("trial", [_case("case", True)], validated_rate=1.0)
    protocol = run_protocol(result)
    result = result.model_copy(
        update={
            "measurement_protocol": protocol,
            "measurement_protocol_digest": digest_document(protocol),
        }
    )
    calls = []

    def fake_run(*args, **kwargs):
        calls.append(kwargs["case_id"])
        return result

    monkeypatch.setattr("arena.experiments.repeated.run_benchmark", fake_run)
    report = run_repeated_benchmark(
        Path("benchmark_sets/audit_v1"),
        lambda: object(),
        trials=5,
        mode="full",
        output_dir=Path("runs"),
        persist=False,
        case_id="one-case",
        seed=7,
    )

    assert report["claim"] == "descriptive_trials_not_a_model_ranking"
    assert report["trial_count"] == 5
    assert sorted(calls) == ["one-case"] * 5
    assert report["aggregate"]["detection_f_beta"]["count"] == 5
    assert report["aggregate"]["detection_f_beta"]["mean"] == 1.0
    assert report["aggregate"]["complete_runs"] == 5
    assert report["limitations"]


def test_repeated_evaluation_rejects_incomplete_or_unbound_trials(monkeypatch):
    from tests.test_comparison import _case, _run

    first = _run("first", [_case("case", True)], validated_rate=1.0)
    second = _run("second", [_case("case", True)], validated_rate=1.0)
    second = second.model_copy(update={"run_status": "partial", "coverage_rate": 0.5})
    results = iter([first, second])
    monkeypatch.setattr(
        "arena.experiments.repeated.run_benchmark", lambda *args, **kwargs: next(results)
    )

    report = run_repeated_benchmark(
        Path("benchmark_sets/audit_v1"),
        lambda: object(),
        trials=2,
        mode="full",
        output_dir=Path("runs"),
        persist=False,
        case_id="one-case",
    )

    assert report["claim"] == "not_comparable"
    assert report["protocol_status"] == "rejected"
    assert "run_not_complete" in report["protocol_reasons"]
    assert "incomplete_coverage" in report["protocol_reasons"]
    assert report["aggregate"] is None


def test_repeated_evaluation_rejects_forged_protocol_documents(monkeypatch):
    from tests.test_comparison import _case, _run

    result = _run("forged", [_case("case", True)], validated_rate=1.0)
    protocol = run_protocol(result)
    protocol["coverage_denominator"] = "forged-population"
    result = result.model_copy(
        update={
            "measurement_protocol": protocol,
            "measurement_protocol_digest": digest_document(protocol),
        }
    )
    monkeypatch.setattr("arena.experiments.repeated.run_benchmark", lambda *args, **kwargs: result)

    report = run_repeated_benchmark(
        Path("benchmark_sets/audit_v1"),
        lambda: object(),
        trials=5,
        mode="full",
        output_dir=Path("runs"),
        persist=False,
    )

    assert report["protocol_status"] == "rejected"
    assert "measurement_protocol_not_canonical" in report["protocol_reasons"]
    assert report["aggregate"] is None
