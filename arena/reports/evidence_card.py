from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from arena.core.models import CaseResult, RunResult
from arena.experiments.protocol import digest_document, protocol_reasons, run_protocol
from arena.reports.bundle import verify_bundle

EVIDENCE_CARD_SCHEMA = "arena.evidence-card/1"


def _sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _case_card(case: CaseResult, include_patch: bool) -> dict[str, Any]:
    scored = case.scored_findings[0].finding if case.scored_findings else None
    score = case.deterministic_case_score
    if case.execution_unavailable:
        outcome = "not_measured"
    elif case.deterministic_pass is True:
        outcome = "verified"
    else:
        outcome = "failed"
    patch: dict[str, Any] = {
        "proposed": case.patch_provided,
        "applied": case.patch_applied,
        "sha256": case.patch_sha256,
        "baseline_tree": case.patch_baseline_tree,
        "result_tree": case.patch_result_tree,
    }
    if include_patch and case.raw_suggested_patch is not None:
        patch["text"] = case.raw_suggested_patch
        patch["text_sha256"] = _sha256_text(case.raw_suggested_patch)
    finding = None
    if scored is not None:
        finding = {
            "title": scored.title,
            "summary": scored.summary,
            "category": scored.category,
            "severity": scored.severity,
            "file": scored.file,
            "line_start": scored.line_start,
            "line_end": scored.line_end,
            "evidence": scored.evidence,
            "suggested_fix": scored.suggested_fix,
            "confidence": scored.confidence,
        }
    return {
        "case_id": case.case_id,
        "title": case.title,
        "category": case.category,
        "severity": case.severity,
        "input": {
            "touched_files": case.touched_files,
            "context_truncated": case.context_truncated,
        },
        "finding": finding,
        "repair": patch,
        "checks": {
            "tests_ran": case.tests_ran,
            "tests_passed": case.tests_passed,
            "test_evidence_scope": case.test_evidence_scope,
            "junit_report_sha256": case.junit_report_sha256,
            "junit_node_ids_sha256": case.junit_node_ids_sha256,
            "junit_test_count": case.junit_test_count,
            "validators_run": case.validators_run,
            "validators_passed": case.validators_passed,
            "validator_results": [
                {
                    key: result[key]
                    for key in ("name", "passed", "confidence", "message", "evidence", "error")
                    if key in result
                }
                for result in case.validator_results
            ],
        },
        "verdict": {
            "outcome": outcome,
            "deterministic_pass": case.deterministic_pass,
            "validation_eligible": score.validation_eligible if score else False,
            "repair_confidence": case.repair_confidence,
            "failure_reasons": case.failure_reasons,
        },
    }


def build_evidence_card(
    run: RunResult, run_dir: Path | None = None, include_patch: bool = False
) -> dict[str, Any]:
    stored_digest = run.measurement_protocol_digest
    canonical_digest = (
        digest_document(run.measurement_protocol) if run.measurement_protocol else None
    )
    reasons = protocol_reasons(run, stored_digest or "")
    bundle = verify_bundle(run_dir) if run_dir is not None else None
    passed = sum(case.deterministic_pass is True for case in run.case_results)
    failed = sum(case.deterministic_pass is False for case in run.case_results)
    not_measured = sum(case.execution_unavailable for case in run.case_results)
    bundle_info: dict[str, Any] = {
        "verified": bool(bundle and bundle.ok),
        "schema": bundle.schema if bundle else None,
        "bundle_id": bundle.bundle_id if bundle else None,
        "artifact_count": bundle.artifact_count if bundle else None,
        "error": bundle.error if bundle else "run directory not supplied",
    }
    provenance: dict[str, Any] = {
        "source_kind": "local_run",
        "source_label": run_dir.name if run_dir is not None else None,
        "bundle": bundle_info,
        "official_verified": False,
        "runner_attested": False,
    }
    signals = [
        {
            "id": "reproducibility",
            "label": "Reproducibility",
            "status": "partial",
            "value": "Partial",
            "detail": (
                "The run records its protocol, but no independent rerun is attached to this card."
            ),
        },
        {
            "id": "completeness",
            "label": "Completeness",
            "status": "pass"
            if run.coverage_rate == 1.0 and run.run_status == "complete"
            else "partial",
            "value": f"{run.completed_case_count}/{run.eligible_case_count} cases",
            "detail": "Coverage is reported separately from whether each repair passed.",
        },
        {
            "id": "provenance",
            "label": "Provenance",
            "status": "pass" if provenance["bundle"]["verified"] else "partial",
            "value": "Bundle sealed" if provenance["bundle"]["verified"] else "Bundle not sealed",
            "detail": (
                "A sealed inventory binds recorded bytes; it is not an external trust anchor."
            ),
        },
        {
            "id": "comparability",
            "label": "Comparability",
            "status": "pass" if not reasons else "withheld",
            "value": "Eligible" if not reasons else "Withheld",
            "detail": (
                "Eligibility requires aligned protocol, complete coverage, trusted pack "
                "identity, and a clean harness."
            ),
        },
    ]
    limitations = [
        "A deterministic local pass is not an independent quality or productivity claim.",
        "Candidate-influenced JUnit evidence remains inspect-only until runner-attested.",
        "A stored pack checksum is self-consistency unless an external release proof is present.",
    ]
    limitations.extend(reasons)
    return {
        "schema": EVIDENCE_CARD_SCHEMA,
        "card_id": run.run_id,
        "run": {
            "benchmark_set": run.benchmark_set,
            "reviewer": run.reviewer,
            "model": run.model,
            "mode": run.mode,
            "started_at": run.started_at.isoformat(),
            "completed_at": run.completed_at.isoformat(),
            "run_status": run.run_status,
            "execution_backend": run.execution_backend,
            "static_analysis_backend": run.static_analysis_backend,
        },
        "summary": {
            "case_count": run.case_count,
            "eligible_case_count": run.eligible_case_count,
            "completed_case_count": run.completed_case_count,
            "passed_case_count": passed,
            "failed_case_count": failed,
            "not_measured_case_count": not_measured,
            "validated_case_rate": run.deterministic_metrics.validated_case_rate
            if run.deterministic_metrics
            else None,
        },
        "protocol": {
            "stored_digest": stored_digest,
            "canonical_digest": canonical_digest,
            "stored_matches_canonical": stored_digest is not None
            and stored_digest == canonical_digest,
            "frozen": run.measurement_protocol,
            "generated_from_run": run_protocol(run),
            "comparability_reasons": reasons,
        },
        "signals": signals,
        "provenance": provenance,
        "limitations": sorted(set(limitations)),
        "cases": [_case_card(case, include_patch) for case in run.case_results],
    }


def export_evidence_card(
    run_dir: Path,
    output: Path,
    include_patch: bool = False,
) -> dict[str, Any]:
    from arena.reports.json_report import read_json_report

    run = read_json_report(run_dir / "run.json")
    try:
        output.resolve().relative_to(run_dir.resolve())
    except ValueError:
        pass
    else:
        raise ValueError("evidence card output must be outside the sealed run directory")
    card = build_evidence_card(run, run_dir=run_dir, include_patch=include_patch)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(card, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return card
