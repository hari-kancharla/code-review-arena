"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import type { CaseComparison, RunComparison, RunSummary } from "../lib/api";
import type { MarkState } from "../lib/trace";
import { CaseFigure } from "./compare/CaseFigure";
import { CaseTable } from "./compare/CaseTable";
import { MetricTable } from "./compare/MetricTable";
import { SideRows } from "./compare/SideRows";
import { buildCaseViews, splitByGroup, summarizeSide } from "./compare/model";
import s from "./compare/compare.module.css";
import { Chips, Picker } from "./viz/Filters";
import { Mark, TraceLegend } from "./viz/Trace";
import { ViewSwitch } from "./viz/ViewSwitch";

const filters = [
  "all",
  "changed",
  "improved",
  "regressed",
  "fail_to_pass",
  "pass_to_fail",
  "not_validated",
  "unchanged",
  "unknown",
  "not_comparable",
] as const;
type Filter = (typeof filters)[number];

export function ComparisonWorkbench({ runs }: { runs: RunSummary[] }) {
  const searchParams = useSearchParams();
  const router = useRouter();
  const runIds = useMemo(() => new Set(runs.map((run) => run.id)), [runs]);
  // With nothing chosen, open on the newest run that recorded metrics rather than
  // the newest run of any kind, which is often a crashed one.
  const scored = (run: RunSummary) => run.validated_case_rate != null;
  // A complete run over more than one case: single-case gate runs make a poor default pair.
  const full = (run: RunSummary) => scored(run) && run.run_status === "complete" && (run.eligible_case_count ?? 0) > 1;
  const defaultBaseline = (runs.find(full) ?? runs.find(scored) ?? runs[0])?.id ?? "";
  const requestedBaseline = searchParams.get("baseline");
  const baselineId = requestedBaseline && runIds.has(requestedBaseline)
    ? requestedBaseline
    : defaultBaseline;
  const baselineRun = runs.find((item) => item.id === baselineId);
  const comparable = (run: RunSummary) =>
    run.id !== baselineId &&
    run.benchmark_set === baselineRun?.benchmark_set &&
    run.schema_version === baselineRun?.schema_version;
  const otherReviewer = (run: RunSummary) => run.reviewer !== baselineRun?.reviewer || run.model !== baselineRun?.model;
  // Prefer a scored run from a different reviewer on the same pack: the pair most likely to differ.
  const defaultCandidate = (
    runs.find(
      (run) => comparable(run) && full(run) && otherReviewer(run) && run.eligible_case_count === baselineRun?.eligible_case_count,
    ) ??
    runs.find((run) => comparable(run) && scored(run) && otherReviewer(run)) ??
    runs.find((run) => comparable(run) && scored(run)) ??
    runs.find(comparable)
  )?.id ?? "";
  const requestedCandidate = searchParams.get("candidate");
  const candidateId = requestedCandidate && runIds.has(requestedCandidate) && requestedCandidate !== baselineId
    ? requestedCandidate
    : defaultCandidate;
  const requestedFilter = searchParams.get("filter") as Filter | null;
  const filter: Filter = requestedFilter && filters.includes(requestedFilter)
    ? requestedFilter
    : "all";
  const requestKey = `${baselineId}:${candidateId}`;
  const [result, setResult] = useState<{ key: string; value: RunComparison } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const comparison = result?.key === requestKey ? result.value : null;

  useEffect(() => {
    if (!baselineId || !candidateId) return;
    const next = new URLSearchParams();
    next.set("baseline", baselineId);
    next.set("candidate", candidateId);
    if (filter !== "all") next.set("filter", filter);
    if (next.toString() !== searchParams.toString()) {
      router.replace(`/compare?${next}`, { scroll: false });
    }
  }, [baselineId, candidateId, filter, router, searchParams]);

  useEffect(() => {
    setResult(null);
    setError(null);
    setLoading(false);
    if (!baselineId || !candidateId || baselineId === candidateId) return;
    const controller = new AbortController();
    setLoading(true);
    const params = new URLSearchParams({ baseline: baselineId, candidate: candidateId });
    fetch(`/api/arena/runs/compare?${params}`, {
      cache: "no-store",
      signal: controller.signal,
    })
      .then(async (response) => {
        if (!response.ok) throw new Error(`The API could not compare these runs (status ${response.status}).`);
        return (await response.json()) as RunComparison;
      })
      .then((payload) => setResult({ key: requestKey, value: payload }))
      .catch((cause: unknown) => {
        if (cause instanceof DOMException && cause.name === "AbortError") return;
        setError(cause instanceof Error ? cause.message : "The comparison request failed.");
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [baselineId, candidateId, requestKey]);

  const selectRun = (kind: "baseline" | "candidate", id: string) => {
    const next = new URLSearchParams(searchParams.toString());
    next.set(kind, id);
    if (kind === "baseline" && next.get("candidate") === id) next.delete("candidate");
    router.replace(`/compare?${next}`, { scroll: false });
  };

  const selectFilter = (value: Filter) => {
    const next = new URLSearchParams(searchParams.toString());
    if (value === "all") next.delete("filter");
    else next.set("filter", value);
    router.replace(`/compare?${next}`, { scroll: false });
  };

  const visibleCases = useMemo(() => {
    const filtered = comparison?.cases.filter((item) => {
      if (filter === "all") return true;
      if (filter === "changed") return item.evidence_changed;
      return item.transition === filter;
    }) ?? [];
    return [...filtered].sort(compareCasePriority);
  }, [comparison, filter]);

  const caseViews = useMemo(() => buildCaseViews(comparison?.cases ?? []), [comparison]);
  const { changed, unchanged } = useMemo(() => splitByGroup(caseViews), [caseViews]);

  if (!runs.length) {
    return (
      <div className={s.root}>
        <section className={s.empty}>
          <h2 className={s.title}>No runs to compare</h2>
          <p>Record at least two runs, then open this page again.</p>
        </section>
      </div>
    );
  }

  const baselineOptions = runs.map((run) => ({ value: run.id, label: runLabel(run) }));
  const candidateOptions = [
    ...(candidateId ? [] : [{ value: "", label: "No candidate run" }]),
    ...baselineOptions.filter((option) => option.value !== baselineId),
  ];
  const status = comparison ? comparabilityOf(comparison) : null;
  const absentMarks = caseViews.some((view) => view.group === "baseline-only" || view.group === "candidate-only");

  return (
    <div aria-busy={loading} className={s.root}>
      <section aria-label="Choose runs to compare" className={s.pick}>
        <div className={s.slot}>
          <Picker label="Baseline" onChange={(id) => selectRun("baseline", id)} options={baselineOptions} value={baselineId} />
        </div>
        <span aria-hidden="true" className={s.arrow}>
          →
        </span>
        <div className={s.slot}>
          {runs.length < 2 ? (
            <p className={s.lone}>
              <span>Candidate</span>
              No candidate run
            </p>
          ) : (
            <Picker
              label="Candidate"
              onChange={(id) => {
                if (id) selectRun("candidate", id);
              }}
              options={candidateOptions}
              value={candidateId}
            />
          )}
        </div>
      </section>

      {runs.length < 2 ? (
        <p className={s.message}>Only one run is saved. Record another to compare with it.</p>
      ) : null}
      {loading ? (
        <p aria-live="polite" className={s.message} role="status">
          Loading comparison…
        </p>
      ) : null}
      {error ? (
        <p className={s.message} data-kind="error" role="alert">
          {error}
        </p>
      ) : null}

      {comparison && status ? (
        <>
          <section aria-label="Comparison status" className={s.status}>
            <p className={s.verdict}>
              <Mark state={status.mark} />
              <span>{status.line}</span>
            </p>
            <ul className={s.reasons}>
              {status.notes.map((note) => (
                <li key={note}>{note}</li>
              ))}
            </ul>
          </section>
          <p aria-live="polite" className="ui-visually-hidden" role="status">
            Comparison ready: {comparison.summary.case_count} cases, {comparison.summary.validation_case_count} execution-backed, {comparison.summary.improved} improved, {comparison.summary.regressed} regressed.
          </p>

          <section aria-labelledby="compare-repaired" className={s.section}>
            <div className={s.head}>
              <h2 className={s.title} id="compare-repaired">
                Repaired cases
              </h2>
              <div className={s.keys}>
                <TraceLegend />
                <ul className={s.extraKeys}>
                  <li>
                    <i className={s.keyUnderline} /> differs from baseline
                  </li>
                  {absentMarks ? (
                    <li>
                      <Mark state="unknown" /> not in this run
                    </li>
                  ) : null}
                </ul>
              </div>
            </div>
            <SideRows
              rows={[
                { label: "Baseline", side: comparison.baseline, summary: summarizeSide(caseViews, "baseline", comparison.baseline) },
                { label: "Candidate", side: comparison.candidate, summary: summarizeSide(caseViews, "candidate", comparison.candidate) },
              ]}
            />
          </section>

          <section aria-labelledby="compare-cases" className={s.section}>
            <h2 className={s.title} id="compare-cases">
              Case by case
            </h2>
            <ViewSwitch
              aside={
                <p className={s.tally}>
                  {caseViews.length} {caseViews.length === 1 ? "case" : "cases"} · {changed.length} with a difference
                </p>
              }
              figure={<CaseFigure changed={changed} key={requestKey} unchanged={unchanged} />}
              id="compare-cases"
              label="Cases"
              table={
                <div className={s.tableView}>
                  <Chips
                    label="Show"
                    onChange={(value) => selectFilter(value as Filter)}
                    options={filters
                      .filter((item) => item === "all" || item === filter || filterCount(comparison, item) > 0)
                      .map((item) => ({ value: item, label: filterLabel(item), count: filterCount(comparison, item) }))}
                    value={filter}
                  />
                  {visibleCases.length ? (
                    <CaseTable
                      cases={visibleCases}
                      directional={
                        comparison.baseline.trust.official_verified === true &&
                        comparison.candidate.trust.official_verified === true
                      }
                    />
                  ) : (
                    <p className={s.note}>No cases match this filter.</p>
                  )}
                </div>
              }
            />
          </section>

          <section aria-labelledby="compare-metrics" className={s.section}>
            <h2 className={s.title} id="compare-metrics">
              Metrics
            </h2>
            <MetricTable comparison={comparison} />
          </section>
        </>
      ) : null}
    </div>
  );
}

function runLabel(run: RunSummary) {
  return `${run.benchmark_set} · ${run.model && run.model !== "default" ? `${run.reviewer}:${run.model}` : run.reviewer} · ${run.id}`;
}

/** The one line that says what this pair supports, and the facts behind it, each said once. */
function comparabilityOf(comparison: RunComparison): { mark: MarkState; line: string; notes: string[] } {
  if (comparison.alignment_eligible && comparison.directional_eligible) {
    return {
      mark: "pass",
      line: "Comparable: directional statistics shown",
      notes: [
        "Scoring inputs align: pack and snapshot, case set, mode, beta, harness revision, validation eligibility, and per-case image identity.",
        "Trust remains self-reported rather than officially verified.",
      ],
    };
  }
  const line = "Inspect only: differences shown, no verdict";
  if (comparison.alignment_eligible) {
    return { mark: "fail", line, notes: ["Scoring inputs align. One or both runs fail the default trust policy."] };
  }
  return { mark: "fail", line, notes: [...new Set(comparison.reasons.map(reasonLabel))] };
}

function compareCasePriority(left: CaseComparison, right: CaseComparison) {
  const transitionPriority: Record<CaseComparison["transition"], number> = {
    regressed: 0,
    pass_to_fail: 1,
    improved: 2,
    fail_to_pass: 3,
    unknown: 5,
    not_validated: 6,
    not_comparable: 7,
    unchanged: 8,
    same_outcome: 8,
  };
  const severityPriority: Record<string, number> = {
    critical: 0,
    high: 1,
    medium: 2,
    low: 3,
  };
  return (
    transitionPriority[left.transition] - transitionPriority[right.transition] ||
    (severityPriority[left.severity] ?? 9) - (severityPriority[right.severity] ?? 9) ||
    left.case_id.localeCompare(right.case_id)
  );
}

function filterCount(comparison: RunComparison, filter: Filter) {
  if (filter === "all") return comparison.cases.length;
  if (filter === "changed") {
    return comparison.cases.filter((item) => item.evidence_changed).length;
  }
  return comparison.cases.filter((item) => item.transition === filter).length;
}

function filterLabel(filter: Filter) {
  if (filter === "not_comparable") return "inspect only";
  if (filter === "not_validated") return "not validated";
  return filter.replaceAll("_", " ");
}

const reasonLabels: Record<string, string> = {
  unsupported_run_schema: "One run uses an unsupported schema.",
  run_not_complete: "One run is not complete.",
  duplicate_case_ids: "At least one run contains duplicate case IDs.",
  incomplete_coverage: "At least one run does not cover the full pack.",
  completed_case_count_mismatch: "A run's completed count does not match its case results.",
  eligible_case_count_mismatch: "A run's eligible count does not match its case results.",
  deterministic_metrics_missing: "A run has no deterministic metrics.",
  metric_beta_mismatch: "A run's F-beta weight does not match its scoring configuration.",
  validation_denominator_mismatch: "A run's count of execution-backed cases does not match its case results.",
  benchmark_mismatch: "The benchmark packs differ.",
  pack_digest_missing: "One run has no recorded pack digest.",
  pack_revision_mismatch: "The pack revisions differ.",
  mode_mismatch: "The run modes differ.",
  beta_mismatch: "The F-beta scoring weights differ.",
  coverage_mismatch: "Both runs cover only part of the pack.",
  snapshot_manifest_missing: "One run has no benchmark snapshot manifest.",
  snapshot_manifest_mismatch: "The benchmark snapshot manifests differ.",
  snapshot_integrity_unverified: "The pack snapshot was not verified in at least one run.",
  scoring_contract_mismatch: "The benchmark or prompt contract differs.",
  harness_revision_missing: "One run has no recorded Arena harness revision.",
  harness_revision_mismatch: "The Arena harness revisions differ.",
  dirty_or_unknown_harness: "At least one run used a dirty or unknown Arena harness state.",
  execution_backend_mismatch: "The execution backends differ.",
  pre_review_evidence_mismatch: "The runs supplied different pre-review execution evidence.",
  static_analysis_not_docker: "Static analysis ran outside the isolated Docker backend.",
  static_analysis_backend_unknown: "The static-analysis execution backend is unknown.",
  case_execution_image_missing: "At least one Docker case lacks an immutable image identity.",
  case_execution_image_mismatch: "The per-case execution image identities differ.",
  reviewer_output_not_exact: "At least one reviewer output was not parsed exactly.",
  pre_review_evidence_revealed: "Pre-review execution evidence was supplied to a reviewer.",
  validation_eligibility_mismatch: "The runs disagree on validation eligibility for at least one case.",
  case_coverage_mismatch: "The runs cover different case sets.",
  // Codes the comparison endpoint also returns, labeled in the same form.
  measurement_protocol_missing: "One run has no recorded measurement protocol.",
  measurement_protocol_invalid: "One run's measurement protocol could not be read.",
  measurement_protocol_digest_invalid: "One run's measurement protocol does not match its recorded digest.",
  measurement_protocol_not_canonical: "One run's protocol digest does not match the protocol rebuilt from the run.",
  measurement_protocol_mismatch: "The measurement protocols differ.",
  static_analysis_backend_mismatch: "The static-analysis backends differ.",
  docker_runtime_mismatch: "The Docker runtimes differ.",
  docker_resource_policy_mismatch: "The Docker resource policies differ.",
};

function reasonLabel(reason: string) {
  return reasonLabels[reason] ?? reason;
}

