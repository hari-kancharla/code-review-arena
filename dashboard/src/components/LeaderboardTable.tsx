"use client";

import Link from "next/link";
import { useDeferredValue, useMemo, useState } from "react";
import { shortStamp } from "../lib/dates";
import { useUrlState } from "../lib/urlState";
import {
  trustReasonLabel,
  type DeterministicMetrics,
  type LeaderboardRow,
} from "../lib/api";
import { CONTROL_BASELINE_NOTE, reviewerDisplayName } from "../lib/reviewers";
import { percent } from "../lib/stats";
import { intervalText, type CaseTrace, type MarkState } from "../lib/trace";
import { EmptyState } from "./EmptyState";
import { Chips, FilterRow, Picker, SearchField } from "./viz/Filters";
import { Mark, ReviewerRows, TraceLegend, type ReviewerRow, type StageSummary } from "./viz/Trace";
import { ViewSwitch } from "./viz/ViewSwitch";

type Metric =
  | "validated_case_rate"
  | "detection_f_beta"
  | "complete_repair_rate"
  | "bug_completeness_rate"
  | "supported_claim_rate"
  | "deterministic_pass_rate"
  | "patch_apply_rate"
  | "test_pass_rate"
  | "structural_pass_rate"
  | "false_positives_per_case"
  | "latency_per_case_ms";

const metricOptions: Metric[] = [
  "validated_case_rate",
  "detection_f_beta",
  "complete_repair_rate",
  "bug_completeness_rate",
  "supported_claim_rate",
  "deterministic_pass_rate",
  "patch_apply_rate",
  "test_pass_rate",
  "structural_pass_rate",
  "false_positives_per_case",
  "latency_per_case_ms",
];
const emptyCommand = `arena run benchmark_sets/audit_v1 --reviewer reference-patch --mode full --allow-local-execution
arena leaderboard runs/ --metric validated_case_rate --beta 1.0`;

const PAGE = 20;

export function LeaderboardTable({
  rows,
  traces = {},
}: {
  rows: LeaderboardRow[];
  /** Per-case records keyed by run id, where the API has them. */
  traces?: Record<string, CaseTrace[]>;
}) {
  const [shown, setShown] = useState(PAGE);
  // Filters live in the query string, so a filtered leaderboard can be linked to.
  const url = useUrlState({
    pack: rows.some((row) => row.benchmark_set === "audit_v1")
      ? "audit_v1"
      : (rows.find((row) => row.benchmark_set)?.benchmark_set ?? "all"),
    rank: "validated_case_rate",
    beta: "1",
    reviewer: "all",
    q: "",
  });
  const set = (key: Parameters<typeof url.set>[0], next: string) => {
    setShown(PAGE);
    url.set(key, next);
  };
  const metric: Metric = metricOptions.includes(url.get("rank") as Metric) ? (url.get("rank") as Metric) : "validated_case_rate";
  const beta = [0.5, 1, 2].includes(Number(url.get("beta"))) ? Number(url.get("beta")) : 1;
  const benchmark = url.get("pack") === "all" ? "" : url.get("pack");
  const reviewer = url.get("reviewer") === "all" ? "" : url.get("reviewer");
  const query = url.get("q");
  const deferredQuery = useDeferredValue(query);
  const benchmarkOptions = Array.from(
    new Set(
      rows
        .map((row) => row.benchmark_set)
        .filter((item): item is string => Boolean(item)),
    ),
  ).sort();
  const reviewerOptions = Array.from(
    new Set(rows.map((row) => reviewerDisplayName(row))),
  ).sort();
  const ascending =
    metric === "false_positives_per_case" || metric === "latency_per_case_ms";
  const sorted = useMemo(
    () =>
      rows
        .filter(
          (row) =>
            !benchmark || !row.benchmark_set || row.benchmark_set === benchmark,
        )
        .filter((row) => !reviewer || reviewerDisplayName(row) === reviewer)
        .filter(
          (row) =>
            !deferredQuery ||
            `${reviewerDisplayName(row)} ${row.model} ${row.benchmark_set} ${row.run_id}`
              .toLowerCase()
              .includes(deferredQuery.toLowerCase()),
        )
        .sort((left, right) => {
          const leftValue = value(left, metric, beta);
          const rightValue = value(right, metric, beta);
          if (leftValue == null) return rightValue == null ? 0 : 1;
          if (rightValue == null) return -1;
          const delta = leftValue - rightValue;
          return ascending ? delta : -delta;
        }),
    [ascending, benchmark, beta, deferredQuery, metric, reviewer, rows],
  );

  // One rank per row under the current ordering, shared by the figure and the table.
  // Rows with the same ranked value share a rank; rows without that value have none.
  const ranks = (() => {
    const out: { rank: number | null; tied: boolean }[] = [];
    let previous: number | null = null;
    sorted.forEach((row, index) => {
      const current = value(row, metric, beta);
      if (current == null) {
        out.push({ rank: null, tied: false });
        return;
      }
      const tied = index > 0 && previous != null && current === previous && out[index - 1].rank != null;
      if (tied) out[index - 1].tied = true;
      out.push({ rank: tied ? out[index - 1].rank : index + 1, tied });
      previous = current;
    });
    return out;
  })();
  const figureRow = (row: LeaderboardRow, index: number) => ({ ...reviewerRow(row, traces[row.run_id]), ...ranks[index] });

  const sortOf = (column: Metric) => (metric === column ? (ascending ? ("ascending" as const) : ("descending" as const)) : undefined);
  // Built-in controls report zero latency; the column appears only when a run was timed.
  const timed = sorted.some((row) => (row.deterministic_metrics?.latency_per_case_ms ?? row.latency_ms ?? 0) > 0);

  if (!rows.length) {
    return (
      <EmptyState
        title="No runs recorded yet"
        message="Run a pack locally to add a row."
        command={emptyCommand}
      />
    );
  }

  return (
    <>
      <FilterRow
        active={url.active - (query ? 1 : 0)}
        count={`${sorted.length} of ${rows.length} runs`}
        search={<SearchField label="Search" onChange={(next) => set("q", next)} placeholder="Reviewer, model, run" value={query} />}
      >
        <Chips
          label="Pack"
          onChange={(next) => set("pack", next)}
          options={[
            { value: "all", label: "All", count: rows.length },
            ...benchmarkOptions.map((option) => ({
              value: option,
              label: option,
              count: rows.filter((row) => row.benchmark_set === option).length,
            })),
          ]}
          value={benchmark || "all"}
        />
        <Picker
          label="Rank by"
          onChange={(next) => set("rank", next)}
          options={metricOptions.map((option) => ({ value: option, label: option }))}
          value={metric}
        />
        {/* Beta only changes the F-beta score, so it is offered only when ranking by it. */}
        {metric === "detection_f_beta" ? (
          <Chips
            label="Beta"
            onChange={(next) => set("beta", next)}
            options={[
              { value: "0.5", label: "0.5 precision" },
              { value: "1", label: "1.0 balanced" },
              { value: "2", label: "2.0 recall" },
            ]}
            value={String(beta)}
          />
        ) : null}
        <Picker
          label="Reviewer"
          onChange={(next) => set("reviewer", next)}
          options={[{ value: "all", label: "All reviewers" }, ...reviewerOptions.map((option) => ({ value: option, label: option }))]}
          value={reviewer || "all"}
        />
      </FilterRow>
      {!sorted.length ? (
        <EmptyState
          title="No matching runs"
          message="Change the filters, or record a new run."
          command={emptyCommand}
        />
      ) : (
        <ViewSwitch
          aside={<TraceLegend />}
          figure={<ReviewerRows ranked rows={sorted.slice(0, shown).map(figureRow)} />}
          id="leaderboard"
          label="Leaderboard"
          table={
            <div aria-label="Table" className="table-scroll" role="region" tabIndex={0}>
              <table className="data-table leaderboard-table">
                <caption className="sr-only">Leaderboard rows as a table</caption>
                <thead>
                  <tr>
                    <th scope="col">#</th>
                    <th scope="col">Reviewer</th>
                    <th aria-sort={sortOf("validated_case_rate")} className="numeric" scope="col" title="validated_case_rate">
                      Repaired
                    </th>
                    <th className="numeric" scope="col">95% interval</th>
                    <th className="numeric" scope="col">Detected</th>
                    <th aria-sort={sortOf("detection_f_beta")} className="numeric" scope="col" title="detection_f_beta">
                      F-beta
                    </th>
                    <th aria-sort={sortOf("patch_apply_rate")} className="numeric" scope="col" title="patch_apply_rate">
                      Applied
                    </th>
                    <th aria-sort={sortOf("test_pass_rate")} className="numeric" scope="col" title="test_pass_rate">
                      Tests
                    </th>
                    <th aria-sort={sortOf("structural_pass_rate")} className="numeric" scope="col" title="structural_pass_rate">
                      Validators
                    </th>
                    <th aria-sort={sortOf("false_positives_per_case")} className="numeric" scope="col" title="false_positives_per_case">
                      False positives
                    </th>
                    {timed ? (
                      <th aria-sort={sortOf("latency_per_case_ms")} className="numeric" scope="col" title="latency_per_case_ms">
                        Latency / case
                      </th>
                    ) : null}
                    <th scope="col">Trust</th>
                  </tr>
                </thead>
                <tbody>
                  {sorted.slice(0, shown).map((row, index) => {
                    const metrics = row.deterministic_metrics;
                    const figure = figureRow(row, index);
                    return (
                      <tr key={`${row.run_id}:${row.mode}`}>
                        <td className="numeric">{figure.rank ?? <Dash />}</td>
                        <td>
                          {figure.href ? <Link href={figure.href}>{figure.name}</Link> : figure.name}
                          <div className="table-subtitle">{figure.meta}</div>
                        </td>
                        <td className="numeric">
                          {figure.repaired == null ? (metrics ? "not measured" : "review only") : `${figure.repaired}/${figure.total}`}
                        </td>
                        <td className="numeric">
                          {figure.low == null || figure.high == null ? <Dash /> : intervalText(figure.low, figure.high)}
                        </td>
                        <td className="numeric">{row.case_count ? `${row.bugs_found}/${row.case_count}` : <Dash />}</td>
                        <td className="numeric">{twoPlaces(dynamicF(metrics, "detection", beta))}</td>
                        <td className="numeric">{wholePercent(metrics?.patch_apply_rate)}</td>
                        <td className="numeric">{wholePercent(metrics?.test_pass_rate)}</td>
                        <td className="numeric">{wholePercent(metrics?.structural_pass_rate)}</td>
                        <td className="numeric">{row.false_positives}</td>
                        {timed ? (
                          <td className="numeric">
                            {formatLatency(metrics?.latency_per_case_ms ?? row.latency_ms / Math.max(1, row.case_count))}
                          </td>
                        ) : null}
                        <td className="trust-cell">
                          {figure.trust ? (
                            <>
                              <Mark state={figure.trust.state} /> {figure.trust.text}
                            </>
                          ) : null}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          }
        />
      )}
      {sorted.length > shown ? (
        <p className="more-row">
          <button className="button" onClick={() => setShown((count) => count + PAGE)} type="button">
            Show {Math.min(PAGE, sorted.length - shown)} more
          </button>
          <span>
            {shown} of {sorted.length} shown
          </span>
        </p>
      ) : null}
      <p className="table-footnote">
        Each column is a case and each row a stage. The axis counts repaired cases, with the 95%
        Wilson interval. Rows without a per-case record show the rate the run reported for each
        stage.
      </p>
      {sorted.some((row) => row.source === "shipped-snapshot") ? (
        <p className="table-footnote">
          Rows marked “shipped audit result” come from the audit snapshot
          committed to this repository, not from your own runs.
        </p>
      ) : null}
      {sorted.some((row) => row.verified === false) ? (
        <p className="table-footnote">
          Rows marked inspect only did not meet the default comparability
          policy (Docker-backed, full coverage, externally verified pack, exact
          reviewer output, and a reviewer unable to reach the answer key) and are shown here only because this view includes
          them.
        </p>
      ) : null}
      <p className="table-footnote">{CONTROL_BASELINE_NOTE}</p>
    </>
  );
}

/** Trust in words, with the mark that stands for it. */
function trustOf(row: LeaderboardRow): ReviewerRow["trust"] {
  if (row.source === "shipped-snapshot") return { state: "unknown", text: "shipped audit result" };
  if (row.verified === false) {
    const reasons = row.verification_reasons?.map(trustReasonLabel) ?? ["Did not meet the default policy"];
    return {
      state: "fail",
      text: "inspect only",
      detail: (
        <ul>
          {reasons.map((reason, index) => (
            <li key={`${reason}-${index}`}>{reason}</li>
          ))}
        </ul>
      ),
    };
  }
  if (row.verified === true) return { state: "pass", text: "policy eligible" };
  if (row.attestation?.ok === true) return { state: "pass", text: "runner-attested" };
  return { state: "unknown", text: "trust not recorded" };
}

/** Stage rows for a run with no per-case record: the rates it reported, in tenths. */
function summaryOf(row: LeaderboardRow): StageSummary[] | undefined {
  const metrics = row.deterministic_metrics;
  if (!metrics) return undefined;
  const eligible = row.validated_eligible_case_count ?? row.case_count;
  const tenths = (value: number | null | undefined) => (value == null ? null : Math.round(Math.max(0, Math.min(1, value)) * 10));
  return [
    { label: "Detected", filled: row.case_count ? tenths(row.bugs_found / row.case_count) : null, total: 10, text: `${row.bugs_found}/${row.case_count}` },
    { label: "Applied", filled: tenths(metrics.patch_apply_rate), total: 10, text: metrics.patch_apply_rate == null ? "–" : percent(metrics.patch_apply_rate) },
    { label: "Tests", filled: tenths(metrics.test_pass_rate), total: 10, text: metrics.test_pass_rate == null ? "–" : percent(metrics.test_pass_rate) },
    { label: "Validators", filled: tenths(metrics.structural_pass_rate), total: 10, text: metrics.structural_pass_rate == null ? "–" : percent(metrics.structural_pass_rate) },
    {
      label: "Repaired",
      filled: tenths(metrics.validated_case_rate),
      total: 10,
      text: row.deterministic_passes == null ? "–" : `${row.deterministic_passes}/${eligible}`,
      repaired: true,
    },
  ];
}

/** One leaderboard row as a reviewer row of the figure. */
function reviewerRow(row: LeaderboardRow, cases: CaseTrace[] | undefined): ReviewerRow {
  const metrics = row.deterministic_metrics;
  const caseTotal = cases?.length ?? row.case_count;
  // The repaired count and its interval are over the cases that have an executable
  // gate, which can be fewer than the pack. Both come from the run's own record.
  const gated = metrics ? (row.validated_eligible_case_count ?? caseTotal) : caseTotal;
  const sameBase = gated === caseTotal;
  const repaired = !metrics
    ? null
    : (row.deterministic_passes ?? (cases && sameBase ? cases.filter((item) => item.repaired).length : null));
  const detected = cases ? cases.filter((item) => item.detected).length : row.case_count ? row.bugs_found : null;
  const stamp = shortStamp(row.completed_at);
  return {
    id: `${row.run_id}:${row.mode}`,
    name: row.model && row.model !== "default" ? `${row.reviewer}:${row.model}` : row.reviewer,
    meta: [row.benchmark_set, row.mode, caseTotal === 1 ? "1 case" : null, stamp].filter(Boolean).join(" · "),
    trust: trustOf(row),
    href: row.detail_available === false ? "/reports/audit-v1" : `/runs/${row.run_id}`,
    // A review-mode run has no patch stages: only its detections are drawn.
    cases: metrics ? cases : undefined,
    summary: metrics ? (cases ? undefined : summaryOf(row)) : detectionOnly(row, detected, caseTotal),
    repaired,
    // The ring shares the axis only when both counts are over the same cases.
    detected: metrics && !sameBase ? null : detected,
    total: Math.max(1, gated),
    low: metrics?.validated_case_rate_ci_low ?? null,
    high: metrics?.validated_case_rate_ci_high ?? null,
    result:
      repaired == null
        ? metrics
          ? "not measured"
          : "review only"
        : `${repaired}/${gated}${sameBase ? "" : " execution-backed"} · ${intervalText(metrics?.validated_case_rate_ci_low, metrics?.validated_case_rate_ci_high)}`,
    note: !metrics
      ? "Review mode: no patch stages ran"
      : sameBase
        ? undefined
        : `${caseTotal - gated} of ${caseTotal} cases ${caseTotal - gated === 1 ? "is" : "are"} not execution-backed (no runnable tests) and left out of the repaired count`,
  };
}

/** The one stage a review-mode run records. */
function detectionOnly(row: LeaderboardRow, detected: number | null, total: number): StageSummary[] | undefined {
  if (detected == null || !total) return undefined;
  return [{ label: "Detected", filled: Math.round((detected / total) * 10), total: 10, text: `${detected}/${total}` }];
}

function dynamicF(
  metrics: DeterministicMetrics | null | undefined,
  tier: "detection" | "validated",
  beta: number,
) {
  if (!metrics) return null;
  const precision =
    tier === "detection"
      ? metrics.detection_precision
      : metrics.validated_precision;
  const recall =
    tier === "detection" ? metrics.detection_recall : metrics.validated_recall;
  const weight = beta * beta;
  return precision + recall === 0
    ? 0
    : ((1 + weight) * precision * recall) / (weight * precision + recall);
}

function value(
  row: LeaderboardRow,
  metric: Metric,
  beta: number,
): number | null {
  const metrics = row.deterministic_metrics;
  if (!metrics) return null;
  if (metric === "detection_f_beta")
    return dynamicF(metrics, "detection", beta) ?? 0;
  if (metric === "latency_per_case_ms") return metrics.latency_per_case_ms;
  return metrics[metric];
}

/** A value the run did not record. */
function Dash() {
  return <span aria-label="not measured">–</span>;
}

function twoPlaces(value: number | null | undefined) {
  return value == null ? <Dash /> : value.toFixed(2);
}

function wholePercent(value: number | null | undefined) {
  return value == null ? <Dash /> : `${Math.round(value * 100)}%`;
}

function formatLatency(value: number | null | undefined) {
  return value == null ? <Dash /> : `${Math.round(value)} ms`;
}
