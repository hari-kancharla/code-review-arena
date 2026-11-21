import Link from "next/link";

import { fetchJson, type LeaderboardRow } from "../../lib/api";
import { loadReportLeaderboardRows } from "../../lib/auditReport";
import { wilson } from "../../lib/stats";
import { intervalText } from "../../lib/trace";
import s from "./Results.module.css";

/** Live rows from the local API, or nothing if it does not answer quickly. */
async function liveRows(): Promise<LeaderboardRow[]> {
  // Rendered with the page, so a slow API may hold it only briefly before the shipped rows are used alone.
  const timeout = new Promise<LeaderboardRow[]>((resolve) => setTimeout(() => resolve([]), 1500));
  const request = fetchJson<LeaderboardRow[]>("/leaderboard?include_unverified=true").catch(() => []);
  return Promise.race([request, timeout]);
}

/**
 * The highest-scoring recorded results. Rows from the shipped audit results are
 * labeled as such so they are never mistaken for the reader's own runs.
 */
export async function ResultsTable() {
  const live = await liveRows();
  const rows = [...live, ...loadReportLeaderboardRows()]
    .filter((row) => row.deterministic_metrics)
    .sort(
      (a, b) =>
        (b.deterministic_metrics?.validated_case_rate ?? 0) - (a.deterministic_metrics?.validated_case_rate ?? 0) ||
        Date.parse(b.completed_at) - Date.parse(a.completed_at),
    )
    .slice(0, 6);

  if (!rows.length) {
    return (
      <p className={s.empty}>
        No recorded runs yet. Run a repair gate and the result appears here.
      </p>
    );
  }

  return (
    <>
      <div aria-hidden="true" className={s.head}>
        <span>Reviewer</span>
        <span>Pack</span>
        <span>Detection F-beta</span>
        <span>Repaired</span>
        <span>Source</span>
      </div>
      <ol className={s.list} data-stagger="">
        {rows.map((row) => {
          const m = row.deterministic_metrics;
          const n = row.validated_eligible_case_count ?? row.case_count;
          // The count is printed only where the run recorded it. The shipped audit rows
          // carry the rate alone, so they show the rate.
          const k = row.deterministic_passes;
          const rate = m?.validated_case_rate ?? null;
          const interval = k != null && n ? wilson(k, n) : null;
          const snapshot = row.source === "shipped-snapshot";
          // Shown as the spec id the CLI takes, so a row can be matched to a command.
          const name = row.model ? `${row.reviewer}:${row.model}` : row.reviewer;
          return (
            <li className={s.row} key={`${row.source}-${row.run_id}-${row.reviewer}-${row.model}`}>
              <span className={s.name}>
                {row.detail_available === false || snapshot ? name : <Link href={`/runs/${row.run_id}`}>{name}</Link>}
              </span>
              <span className={s.detail}>
                <span className={s.cell}>
                  <span className="ui-visually-hidden">Pack </span>
                  {row.benchmark_set ?? "unknown"}
                </span>
                <span className={s.cell}>
                  <span className={s.inlineLabel}>F-beta </span>
                  {m?.detection_f_beta == null ? "not measured" : m.detection_f_beta.toFixed(2)}
                </span>
                <span className={s.result}>
                  {k != null && n && n <= 24 ? (
                    <span aria-hidden="true" className={s.strip}>
                      {Array.from({ length: n }, (_, index) => (
                        <i data-on={index < k ? "" : undefined} key={index} />
                      ))}
                    </span>
                  ) : null}
                  <span>
                    {k == null ? (
                      rate == null ? (
                        "not measured"
                      ) : (
                        <>
                          <b>{Math.round(rate * 100)}%</b> repaired
                        </>
                      )
                    ) : (
                      <>
                        <b>
                          {k}/{n}
                        </b>{" "}
                        repaired{interval ? ` · ${intervalText(interval[0], interval[1])}` : ""}
                      </>
                    )}
                  </span>
                </span>
                <span className={s.source} data-kind={snapshot ? "snapshot" : "live"}>
                  {snapshot ? "Shipped audit result" : "Your run"}
                </span>
              </span>
            </li>
          );
        })}
      </ol>
      <p className={s.footnote}>
        {live.length
          ? "Rows marked shipped audit result come from the audit results committed to this repository. The rest are runs recorded by your local API."
          : "The local API returned no runs, so these rows are the audit results committed to this repository."}{" "}
        The range after each count is its 95% Wilson interval. Controls are deterministic scripts
        built into the benchmark, not models or products.
      </p>
    </>
  );
}
