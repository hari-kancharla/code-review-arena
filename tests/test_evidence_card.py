import pytest

from arena.benchmark.benchmark_runner import run_benchmark
from arena.reports.evidence_card import (
    EVIDENCE_CARD_SCHEMA,
    build_evidence_card,
    export_evidence_card,
)
from arena.reviewers.controls import ControlReviewer


def test_evidence_card_preserves_trace_and_withholds_unsupported_comparability(
    benchmark_dir, tmp_path
):
    case_id = sorted(benchmark_dir.glob("*/case.yaml"))[0].parent.name
    run = run_benchmark(
        benchmark_dir,
        ControlReviewer("perfect_patch"),
        output_dir=tmp_path / "runs",
        db_path=tmp_path / "arena.db",
        mode="full",
        allow_local_execution=True,
        case_id=case_id,
    )
    run_dir = tmp_path / "runs" / run.run_id
    card = build_evidence_card(run, run_dir=run_dir)

    assert card["schema"] == EVIDENCE_CARD_SCHEMA
    assert card["card_id"] == run.run_id
    assert card["provenance"]["bundle"]["verified"] is True
    assert card["protocol"]["stored_matches_canonical"] is True
    assert card["protocol"]["comparability_reasons"]
    assert card["summary"]["case_count"] == 1
    assert card["cases"][0]["repair"]["applied"] is True
    assert card["cases"][0]["checks"]["test_evidence_scope"] == "candidate_influenced"
    assert "text" not in card["cases"][0]["repair"]


def test_evidence_card_can_include_patch_text_for_local_inspection(benchmark_dir, tmp_path):
    case_id = sorted(benchmark_dir.glob("*/case.yaml"))[0].parent.name
    run = run_benchmark(
        benchmark_dir,
        ControlReviewer("perfect_patch"),
        output_dir=tmp_path / "runs",
        db_path=tmp_path / "arena.db",
        mode="full",
        allow_local_execution=True,
        case_id=case_id,
    )
    card = build_evidence_card(run, include_patch=True)

    assert card["cases"][0]["repair"]["text"]
    assert card["cases"][0]["repair"]["text_sha256"]


def test_evidence_card_refuses_to_write_inside_the_sealed_run(benchmark_dir, tmp_path):
    case_id = sorted(benchmark_dir.glob("*/case.yaml"))[0].parent.name
    run = run_benchmark(
        benchmark_dir,
        ControlReviewer("perfect_patch"),
        output_dir=tmp_path / "runs",
        db_path=tmp_path / "arena.db",
        mode="full",
        allow_local_execution=True,
        case_id=case_id,
    )
    run_dir = tmp_path / "runs" / run.run_id

    with pytest.raises(ValueError, match="outside the sealed run directory"):
        export_evidence_card(run_dir, run_dir / "card.json")
