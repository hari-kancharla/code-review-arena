"use client";

import Link from "next/link";
import { useDeferredValue, useMemo, useState } from "react";
import type { RunSummary } from "../lib/api";
import { useUrlState } from "../lib/urlState";
import { StatusBadge } from "./StatusBadge";
import { Chips, FilterRow, Picker, SearchField } from "./viz/Filters";
import { RunLedger } from "./viz/RunLedger";
import { ViewSwitch } from "./viz/ViewSwitch";

/** Table rows shown before "Show more". */
const PAGE = 50;

const DEFAULTS = { q: "", benchmark: "all", reviewer: "all", trust: "all", status: "all" };

const stopped = (run: RunSummary) => ["invalid", "failed"].includes(run.run_status ?? "");

export function RunExplorer({ runs }: { runs: RunSummary[] }) {
  const url = useUrlState(DEFAULTS);
  const query = url.get("q");
  const benchmark = url.get("benchmark");
  const reviewer = url.get("reviewer");
  const trust = url.get("trust");
  const status = url.get("status");
  const deferredQuery = useDeferredValue(query);
  const [shown, setShown] = useState(PAGE);

  const count = (values: string[]) => {
    const tally = new Map<string, number>();
    for (const value of values) tally.set(value, (tally.get(value) ?? 0) + 1);
    return [...tally].sort((a, b) => a[0].localeCompare(b[0]));
  };
  const benchmarks = useMemo(() => count(runs.map((run) => run.benchmark_set)), [runs]);
  const reviewers = useMemo(() => count(runs.map((run) => run.reviewer)), [runs]);

  const filtered = useMemo(() => {
    const needle = deferredQuery.trim().toLowerCase();
    return runs.filter((run) => {
      if (benchmark !== "all" && run.benchmark_set !== benchmark) return false;
      if (reviewer !== "all" && run.reviewer !== reviewer) return false;
      if (status === "complete" && run.run_status !== "complete") return false;
      if (status === "invalid" && !stopped(run)) return false;
      if (trust === "complete" && !completeRun(run)) return false;
      if (trust === "inspect" && completeRun(run)) return false;
      if (trust === "attested" && run.attestation?.ok !== true) return false;
      if (!needle) return true;
      return [run.id, run.reviewer, run.model, run.benchmark_set]
        .filter(Boolean)
        .some((value) => value!.toLowerCase().includes(needle));
    });
  }, [benchmark, deferredQuery, reviewer, runs, status, trust]);

  const setFilter = (key: keyof typeof DEFAULTS, value: string) => {
    setShown(PAGE);
    url.set(key, value);
  };

  return (
    <section className="run-explorer">
      <div aria-label="Filter runs" role="search">
        <FilterRow
          active={url.active - (query ? 1 : 0)}
          count={`${filtered.length} of ${runs.length} runs`}
          search={<SearchField label="Search" onChange={(next) => setFilter("q", next)} placeholder="Run, model, reviewer" value={query} />}
        >
          <Chips
            label="Pack"
            onChange={(next) => setFilter("benchmark", next)}
            options={[
              { value: "all", label: "All", count: runs.length },
              ...benchmarks.map(([value, total]) => ({ value, label: value, count: total })),
            ]}
            value={benchmark}
          />
          <Picker
            label="Reviewer"
            onChange={(next) => setFilter("reviewer", next)}
            options={[
              { value: "all", label: "All reviewers" },
              ...reviewers.map(([value, total]) => ({ value, label: value, count: total })),
            ]}
            value={reviewer}
          />
          <Chips
            label="Status"
            onChange={(next) => setFilter("status", next)}
            options={[
              { value: "all", label: "All" },
              { value: "complete", label: "Complete", count: runs.filter((run) => run.run_status === "complete").length },
              { value: "invalid", label: "Invalid or failed", count: runs.filter(stopped).length },
            ]}
            value={status}
          />
          <Chips
            label="Evidence"
            onChange={(next) => setFilter("trust", next)}
            options={[
              { value: "all", label: "All" },
              { value: "complete", label: "Full coverage", count: runs.filter(completeRun).length },
              { value: "inspect", label: "Partial or not complete", count: runs.filter((run) => !completeRun(run)).length },
              {
                value: "attested",
                label: "Runner-attested",
                count: runs.filter((run) => run.attestation?.ok === true).length,
              },
            ]}
            value={trust}
          />
        </FilterRow>
      </div>
      {!filtered.length ? (
        <p className="empty-inline">
          No runs match these filters. <Link href="/runs">Clear filters</Link>
        </p>
      ) : (
        <ViewSwitch
          figure={<RunLedger runs={filtered} />}
          id="runs"
          label="Runs"
          table={
            <>
              <div aria-label="Table" className="table-scroll" role="region" tabIndex={0}>
                <table className="data-table">
                  <caption className="sr-only">Runs that match the filters</caption>
                  <thead>
                    <tr>
                      <th scope="col">Run</th>
                      <th scope="col">Reviewer</th>
                      <th scope="col">Pack</th>
                      <th scope="col">Status</th>
                      <th scope="col">Trust</th>
                      <th className="numeric" scope="col">Repaired</th>
                      <th className="numeric" scope="col">Detection F-beta</th>
                      <th className="numeric" scope="col">Cases completed</th>
                      <th className="numeric" scope="col">Latency</th>
                    </tr>
                  </thead>
                  <tbody>
                    {filtered.slice(0, shown).map((run) => (
                      <tr key={run.id}>
                        <td>
                          <Link href={`/runs/${run.id}`}>{run.id}</Link>
                        </td>
                        <td>
                          {run.reviewer}
                          {run.model ? `:${run.model}` : ""}
                        </td>
                        <td>{run.benchmark_set}</td>
                        <td>{runStatus(run)}</td>
                        <td>
                          {run.comparability?.eligible === true
                            ? "policy eligible"
                            : run.comparability?.eligible === false
                              ? "inspect only"
                              : "trust not recorded"}
                        </td>
                        <td className="numeric">{rate(run.validated_case_rate)}</td>
                        <td className="numeric">{score(run.detection_f_beta)}</td>
                        <td className="numeric">
                          {run.eligible_case_count == null ? "–" : `${run.completed_case_count ?? 0}/${run.eligible_case_count}`}
                        </td>
                        <td className="numeric">{run.total_latency_ms ? `${(run.total_latency_ms / 1000).toFixed(2)}s` : "–"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {filtered.length > shown ? (
                <p className="more-row">
                  <button className="button" onClick={() => setShown((value) => value + PAGE)} type="button">
                    Show {Math.min(PAGE, filtered.length - shown)} more
                  </button>
                  <span>
                    {shown} of {filtered.length} shown
                  </span>
                </p>
              ) : null}
            </>
          }
        />
      )}
    </section>
  );
}

function completeRun(run: RunSummary) {
  return run.schema_version === 2 && run.run_status === "complete" && run.coverage_rate === 1;
}

function runStatus(run: RunSummary) {
  if (run.schema_version == null) return <StatusBadge tone="neutral">Schema not recorded</StatusBadge>;
  if (run.schema_version > 2) return <StatusBadge tone="danger">Unsupported schema</StatusBadge>;
  if (run.schema_version < 2 || (run.run_status && run.run_status !== "complete")) {
    return <StatusBadge tone={run.run_status === "invalid" || run.run_status === "failed" ? "danger" : "warning"}>
      {run.run_status === "complete" ? "Older schema" : (run.run_status ?? "Status not recorded")}
    </StatusBadge>;
  }
  if (run.comparability?.eligible !== true) {
    return (
      <StatusBadge tone={run.comparability ? "warning" : "neutral"}>
        {run.comparability ? "Inspect only" : "Trust not recorded"}
      </StatusBadge>
    );
  }
  if (run.validated_case_rate == null) return <StatusBadge tone="neutral">Review only</StatusBadge>;
  if (run.validated_case_rate === 1) return <StatusBadge tone="success">Validated</StatusBadge>;
  if ((run.detection_f_beta ?? 0) > run.validated_case_rate) {
    return <StatusBadge tone="warning">Detected, not repaired</StatusBadge>;
  }
  return <StatusBadge tone="danger">Validation failed</StatusBadge>;
}

function score(value: number | null) {
  return value == null ? "–" : value.toFixed(2);
}

function rate(value: number | null) {
  return value == null ? "–" : `${Math.round(value * 100)}%`;
}
