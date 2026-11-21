import Link from "next/link";
import { Fragment, type CSSProperties } from "react";

import { ReviewBlock } from "../../../components/run/ReviewBlock";
import { STATE_WORDS, buildEvidence, shortHash, type Evidence, type EvidencePart } from "../../../components/run/evidence";
import { IntervalRule, Mark, TraceBlock, TraceLegend } from "../../../components/viz/Trace";
import type { CaseResult, RunDetail } from "../../../lib/api";
import { intervalText, markFor, traceFromCase, type CaseTrace, type MarkState, type StageName } from "../../../lib/trace";
import s from "./run.module.css";

import { CapRows } from "../../../components/viz/CapRows";
import { fetchRecord } from "../../../lib/apiPage";
export default async function RunPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const run = await fetchRecord<RunDetail>(`/runs/${id}`);
  const evidence = buildEvidence(run);
  // A run whose every case stopped on a harness error measured nothing: no figure, no rates.
  const nothingCompleted = run.case_results.length === 0 || run.completed_case_count === 0;
  const metrics = run.deterministic_metrics;

  return (
    <div className={s.root}>
      <RunHeader evidence={evidence} run={run} showLatency={!nothingCompleted} />
      {nothingCompleted ? <NothingCompleted run={run} /> : <Result run={run} />}
      <EvidenceSection evidence={evidence} />
      {!nothingCompleted && metrics ? (
        <div className={s.pair}>
          <MetricsSection metrics={metrics} />
          <FailureReasons cases={run.case_results} />
        </div>
      ) : null}
      <CasesSection errorsOnly={nothingCompleted} run={run} />
    </div>
  );
}

/* ---- Header ------------------------------------------------------------------ */

function RunHeader({ run, evidence, showLatency }: { run: RunDetail; evidence: Evidence; showLatency: boolean }) {
  const model = run.model && run.model !== "default" ? run.model : null;
  const stamp = /^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2})/.exec(run.completed_at);
  return (
    <header className={s.head}>
      <p className={s.crumb}>
        <Link className={s.link} href="/runs">
          Runs
        </Link>{" "}
        / {run.run_id}
      </p>
      <h1 className={s.title}>
        {run.reviewer}
        {model ? (
          <>
            :<wbr />
            {model}
          </>
        ) : null}
      </h1>
      <a className={`${s.trust} ${s.link}`} href="#evidence">
        <Mark state={evidence.eligible ? "pass" : "fail"} />
        {evidence.status}
      </a>
      <p className={s.meta}>
        <span>{run.benchmark_set}</span>
        <span>{run.mode}</span>
        <span>prompt {run.metadata.prompt_version}</span>
        <span>
          <time dateTime={run.completed_at}>{stamp ? `${stamp[1]} ${stamp[2]}` : run.completed_at}</time>
        </span>
        <span>{run.metadata.git_commit ?? "commit not recorded"}</span>
        {showLatency && run.total_latency_ms > 0 ? <span>reviewer time {duration(run.total_latency_ms)}</span> : null}
      </p>
    </header>
  );
}

/* ---- Result: the trace block and the repaired count -------------------------- */

function Result({ run }: { run: RunDetail }) {
  const cases = run.case_results;
  const total = cases.length;
  const metrics = run.deterministic_metrics;
  const traces = cases.map(traceFromCase);
  const href = (trace: CaseTrace) => `/runs/${run.run_id}/cases/${trace.id}`;
  const expected = run.eligible_case_count || total;
  const stopped = cases.flatMap((item, index) => (caseError(item) ? [caseNumber(index)] : []));

  const repaired = cases.filter((item) => item.deterministic_pass === true).length;
  const detected = Math.min(run.bugs_found, total);
  const localized = traces.filter((trace) => trace.localized).length;
  const measured = metrics?.validated_case_rate != null;
  const low = metrics?.validated_case_rate_ci_low ?? null;
  const high = metrics?.validated_case_rate_ci_high ?? null;
  const backed = metrics?.validated_eligible_case_count ?? null;

  const captions: string[] = [];
  if (!metrics) captions.push("Review mode: no patch stages ran");
  else if (!measured) captions.push("No execution-backed case in this run, so repair was not measured");
  else if (backed != null && backed !== total) {
    captions.push(`The interval covers the ${backed} execution-backed ${backed === 1 ? "case" : "cases"} of ${total} (those with runnable tests)`);
  } else if (metrics.validated_case_rate != null && Math.abs(metrics.validated_case_rate - repaired / total) > 0.005) {
    // Older runs did not record how many cases were execution-backed, only the rate over them.
    captions.push(`Validated case rate is ${percent(metrics.validated_case_rate)}, counted over execution-backed cases only`);
  }
  if (run.completed_case_count < expected) {
    captions.push(
      `${run.completed_case_count} of ${expected} cases completed` +
        (stopped.length
          ? `. ${stopped.length === 1 ? "Case" : "Cases"} ${stopped.join(", ")} did not complete, so ${stopped.length === 1 ? "its" : "their"} marks are not results`
          : ""),
    );
  }

  return (
    <section aria-labelledby="stages-title">
      <h2 className="ui-visually-hidden" id="stages-title">
        Stages by case
      </h2>
      {/* With four cases or fewer the figure stays narrow, so one case is not
          stretched across the page. */}
      <div className={s.figure} data-few={total <= 4 ? "" : undefined} style={{ "--cases": total } as CSSProperties}>
        {/* The localized count needs a wider count column than a phone has, so the
            narrow block leaves it out and the caption below carries it. */}
        <div className={s.heroWide}>
          {metrics ? (
            <TraceBlock caseHref={href} cases={traces} showLocalized size="hero" />
          ) : (
            <ReviewBlock caseHref={href} cases={traces} showLocalized />
          )}
        </div>
        <div className={s.heroNarrow}>
          {metrics ? <TraceBlock caseHref={href} cases={traces} size="hero" /> : <ReviewBlock caseHref={href} cases={traces} />}
        </div>
        {metrics ? (
          <div className={s.outcome}>
            <IntervalRule detected={detected} high={high} low={low} repaired={measured ? repaired : null} total={total} />
            <p className={s.result}>
              {measured
                ? `${repaired}/${total} · ${low != null && high != null ? `95% interval ${intervalText(low, high)}` : "interval not recorded"}`
                : "Not measured"}
            </p>
          </div>
        ) : null}
      </div>
      <p className={`${s.caption} ${s.narrowOnly}`}>
        {localized} of {total} localized
      </p>
      {captions.map((caption) => (
        <p className={s.caption} key={caption}>
          {caption}
        </p>
      ))}
      <div className={s.legend}>
        <TraceLegend withInterval={Boolean(metrics)} />
      </div>
      <CapRows className={s.narrowOnly} noun="cases" total={cases.length}>
      <ol aria-label="Cases" className={s.caseList}>
        {cases.map((item, index) => {
          const outcome = outcomeOf(item);
          return (
            <li key={item.case_id}>
              <Link className={s.caseItem} href={`/runs/${run.run_id}/cases/${item.case_id}`}>
                <span className={s.caseNumber}>{caseNumber(index)}</span>
                <span className={s.caseId}>
                  <CaseId id={item.case_id} />
                </span>
                <Mark state={outcome.state} />
                <span className="ui-visually-hidden">{outcome.text}</span>
              </Link>
            </li>
          );
        })}
      </ol>
      </CapRows>
    </section>
  );
}

function NothingCompleted({ run }: { run: RunDetail }) {
  const expected = run.eligible_case_count || run.case_results.length;
  const firstError = run.case_results.map(caseError).find(Boolean) ?? null;
  return (
    <section className={s.stopped}>
      <p className={s.stoppedLine}>
        {run.completed_case_count} of {expected} cases completed
      </p>
      {firstError ? (
        <p className={s.stoppedError}>
          <span>First execution error</span>
          <span className={s.mono}>{firstError}</span>
        </p>
      ) : null}
    </section>
  );
}

/* ---- Evidence ledger --------------------------------------------------------- */

function EvidenceSection({ evidence }: { evidence: Evidence }) {
  const present = new Set(evidence.groups.flatMap((group) => group.lines.map((item) => item.state)));
  const states = (["pass", "fail", "unknown", "none"] as const).filter((state) => present.has(state));
  return (
    <section aria-labelledby="evidence-title" className={s.section} id="evidence">
      <h2 className={s.sectionTitle} id="evidence-title">
        Evidence
      </h2>
      <div className={s.evidenceHead}>
        <p className={s.statement}>{evidence.statement}</p>
        <ul className={s.key}>
          {states.map((state) => (
            <li key={state}>
              <Mark state={state} /> {STATE_WORDS[state]}
            </li>
          ))}
        </ul>
      </div>
      {evidence.note ? <p className={s.note}>{evidence.note}</p> : null}
      <div className={s.ledger}>
        {evidence.groups.map((group) => (
          <div className={s.group} key={group.title}>
            <h3 className={s.groupTitle}>{group.title}</h3>
            <ul className={s.lines}>
              {group.lines.map((item) => (
                <li className={s.line} key={`${item.name}:${partsText(item.parts)}`} title={item.why}>
                  <Mark state={item.state} />
                  <span className={s.lineText}>
                    <span className="ui-visually-hidden">{sentenceCase(STATE_WORDS[item.state])}: </span>
                    <span className={s.lineName}>{item.name}</span>
                    <span className={s.lineValue}>
                      <Parts parts={item.parts} />
                    </span>
                    {item.why ? <span className="ui-visually-hidden">. {item.why}</span> : null}
                  </span>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </div>
    </section>
  );
}

function Parts({ parts }: { parts: EvidencePart[] }) {
  return (
    <>
      {parts.map((part, index) => (
        <span key={index}>
          {index > 0 ? " · " : null}
          {typeof part === "string" ? (
            part
          ) : (
            <span className={s.hash} title={part.hash}>
              {shortHash(part.hash)}
            </span>
          )}
        </span>
      ))}
    </>
  );
}

/* ---- Metrics ----------------------------------------------------------------- */

type MetricRow = { name: string; value: string | null; basis?: string };

function MetricsSection({ metrics }: { metrics: NonNullable<RunDetail["deterministic_metrics"]> }) {
  const backed = metrics.validated_eligible_case_count;
  const columns: MetricRow[][] = [
    [
      // The interval for this rate is printed with the figure above.
      { name: "Validated case rate", value: percent(metrics.validated_case_rate), basis: backed != null ? `n=${backed}` : undefined },
      { name: "Deterministic pass rate", value: percent(metrics.deterministic_pass_rate) },
      { name: "Detection F-beta", value: metrics.detection_f_beta.toFixed(2), basis: `beta ${trim(metrics.beta)}` },
      { name: "False positives per case", value: trim(metrics.false_positives_per_case) },
    ],
    [
      { name: "Patch apply rate", value: percent(metrics.patch_apply_rate) },
      { name: "Test pass rate", value: percent(metrics.test_pass_rate) },
      { name: "Structural pass rate", value: percent(metrics.structural_pass_rate) },
      {
        name: "Cost per validated fix",
        value: metrics.cost_per_validated_fix == null ? null : metrics.cost_per_validated_fix === 0 ? "$0" : `$${metrics.cost_per_validated_fix.toFixed(4)}`,
      },
    ],
  ];
  return (
    <section aria-labelledby="metrics-title" className={s.section}>
      <h2 className={s.sectionTitle} id="metrics-title">
        Metrics
      </h2>
      <div className={s.metrics}>
        {columns.map((rows) => (
          <dl className={s.metricList} key={rows[0].name}>
            {rows.map((row) => (
              <div className={s.metric} key={row.name}>
                <dt>
                  {row.name}
                  {row.basis ? <span className={s.basis}>{row.basis}</span> : null}
                </dt>
                <dd data-empty={row.value == null ? "" : undefined}>{row.value ?? "Not measured"}</dd>
              </div>
            ))}
          </dl>
        ))}
      </div>
    </section>
  );
}

/* ---- Failure reasons --------------------------------------------------------- */

const FAILURE_LABELS: Record<string, string> = {
  detection_failed: "Seeded bug was not detected",
  incomplete_bug_detection: "Only some of the seeded bugs were found",
  localization_failed: "Finding was not localized to the expected code",
  patch_required_but_missing: "Patch required but missing",
  patch_apply_failed: "Patch did not apply cleanly",
  patch_unsafe_paths: "Patch referenced a path outside the workspace",
  patch_touched_protected_files: "Patch modified the tests or another protected file",
  tests_failed: "Regression tests did not pass",
  execution_inconclusive: "Tests could not be run to a verdict",
  test_integrity_violation: "The hidden tests changed during the run",
  no_execution_evidence: "No executable gate could confirm the repair",
  structural_validation_failed: "Structural validation failed",
  false_positive: "Unmatched finding exceeded the allowed threshold",
};

function failureLabel(reason: string) {
  if (reason.startsWith("case_execution_error")) return "Case did not complete";
  return FAILURE_LABELS[reason] ?? sentenceCase(reason.replaceAll("_", " "));
}

function FailureReasons({ cases }: { cases: CaseResult[] }) {
  const counts = new Map<string, number>();
  for (const item of cases) for (const reason of item.failure_reasons) counts.set(reason, (counts.get(reason) ?? 0) + 1);
  const rows = Array.from(counts).sort((left, right) => right[1] - left[1]);
  return (
    <section aria-labelledby="reasons-title" className={s.section}>
      <h2 className={s.sectionTitle} id="reasons-title">
        Failure reasons
      </h2>
      {rows.length ? (
        <table className={`${s.table} ${s.reasons}`}>
          <thead className="ui-visually-hidden">
            <tr>
              <th scope="col">Reason</th>
              <th scope="col">Code</th>
              <th className={s.numeric} scope="col">
                Cases
              </th>
            </tr>
          </thead>
          <tbody>
            {rows.map(([reason, count]) => (
              <tr key={reason}>
                <td className={s.reasonName}>{failureLabel(reason)}</td>
                <td className={s.code}>{reason}</td>
                <td className={s.numeric}>
                  {count}/{cases.length}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <p className={`${s.none} ${s.noneRow}`}>No failure reasons recorded</p>
      )}
    </section>
  );
}

/* ---- Cases ------------------------------------------------------------------- */

const PATCH_STAGES: StageName[] = ["Patch", "Applied", "Tests", "Validators"];
const MARK_WORDS: Record<MarkState, string> = {
  pass: "passed",
  fail: "failed",
  none: "did not run",
  repaired: "repaired",
  unknown: "no result",
};

function CasesSection({ run, errorsOnly }: { run: RunDetail; errorsOnly: boolean }) {
  const cases = run.case_results;
  // Review mode has no patch stages to report, so those columns are left out.
  const stages = run.deterministic_metrics ? PATCH_STAGES : [];
  return (
    <section aria-labelledby="cases-title" className={s.section}>
      <h2 className={s.sectionTitle} id="cases-title">
        Cases
      </h2>
      {cases.length ? (
        <CapRows noun="cases" total={cases.length}>
        <div aria-label="Cases table" className={s.tableScroll} role="region" tabIndex={0}>
          <table className={`${s.table} ${s.cases}`}>
            <thead>
              <tr>
                <th className={s.numeric} scope="col">
                  <span className="ui-visually-hidden">Number</span>
                </th>
                <th scope="col">Case</th>
                {errorsOnly ? (
                  <th scope="col">Execution error</th>
                ) : (
                  <>
                    <th className={s.stageCell} scope="col">
                      Detected
                    </th>
                    <th className={s.stageCell} scope="col">
                      Localized
                    </th>
                    {stages.map((stage) => (
                      <th className={s.stageCell} key={stage} scope="col">
                        {stage}
                      </th>
                    ))}
                    <th scope="col">Outcome</th>
                    <th scope="col">Failure reasons</th>
                  </>
                )}
              </tr>
            </thead>
            <tbody>
              {cases.map((item, index) => {
                const trace = traceFromCase(item);
                const error = caseError(item);
                const outcome = outcomeOf(item);
                return (
                  <tr key={item.case_id}>
                    <td className={s.numeric}>{caseNumber(index)}</td>
                    <th className={s.caseCell} scope="row">
                      <Link className={`${s.link} ${s.caseLink}`} href={`/runs/${run.run_id}/cases/${item.case_id}`}>
                        <CaseId id={item.case_id} />
                      </Link>
                      <span className={s.caseFacts}>
                        {item.category} · {item.severity}
                      </span>
                    </th>
                    {errorsOnly ? (
                      <td className={s.code}>{error ?? "not recorded"}</td>
                    ) : (
                      <>
                        <StageCell stage="Detected" state={error ? "unknown" : markFor(trace, "Detected")} />
                        <StageCell stage="Localized" state={error ? "unknown" : item.correct_file && item.correct_line ? "pass" : "fail"} />
                        {stages.map((stage) => (
                          <StageCell key={stage} stage={stage} state={error ? "unknown" : markFor(trace, stage)} />
                        ))}
                        <td className={s.outcomeCell}>
                          <Mark state={outcome.state} />
                          {outcome.text}
                        </td>
                        <td className={s.code}>
                          {item.failure_reasons.length ? (
                            item.failure_reasons.map((reason, position) => (
                              <span key={reason}>
                                {position > 0 ? ", " : null}
                                {/* A code stays on one line; an error message with spaces may wrap. */}
                                <span className={reason.includes(" ") ? undefined : s.reasonCode}>{reason}</span>
                              </span>
                            ))
                          ) : (
                            <span className={s.faint}>none</span>
                          )}
                        </td>
                      </>
                    )}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        </CapRows>
      ) : (
        <p className={s.none}>No case results recorded</p>
      )}
    </section>
  );
}

/** One stage of one case. The stage name is printed only where the table stacks and loses its header row. */
function StageCell({ stage, state }: { stage: string; state: MarkState }) {
  return (
    <td className={s.stageCell}>
      <Mark state={state} />
      <span className={s.stageWord}>{stage}</span>
      <span className="ui-visually-hidden">{MARK_WORDS[state]}</span>
    </td>
  );
}

/** A case id that may break after an underscore where it is allowed to wrap. */
function CaseId({ id }: { id: string }) {
  return (
    <>
      {id.split("_").map((word, position) => (
        <Fragment key={position}>
          {position > 0 ? (
            <>
              _<wbr />
            </>
          ) : null}
          {word}
        </Fragment>
      ))}
    </>
  );
}

/* ---- Helpers ----------------------------------------------------------------- */

/** The harness error that stopped a case before it produced a result, if any. */
function caseError(item: CaseResult): string | null {
  return item.execution_error || item.failure_reasons.find((reason) => reason.startsWith("case_execution_error")) || null;
}

function outcomeOf(item: CaseResult): { state: MarkState; text: string } {
  if (caseError(item)) return { state: "unknown", text: "Did not complete" };
  if (item.deterministic_pass === true) return { state: "repaired", text: "Repair passed" };
  if (item.deterministic_pass === false) return { state: "fail", text: "Repair failed" };
  return { state: "none", text: "Not measured" };
}

const caseNumber = (index: number) => String(index + 1).padStart(2, "0");

const percent = (value: number | null | undefined) => (value == null ? null : `${Math.round(value * 100)}%`);

const trim = (value: number) => String(Math.round(value * 100) / 100);

const sentenceCase = (text: string) => (text ? text[0].toUpperCase() + text.slice(1) : text);

const partsText = (parts: EvidencePart[]) => parts.map((part) => (typeof part === "string" ? part : part.hash)).join(" ");

function duration(ms: number) {
  if (ms < 1000) return `${Math.round(ms)} ms`;
  if (ms < 60_000) return `${(ms / 1000).toFixed(1)} s`;
  const seconds = Math.round(ms / 1000);
  return `${Math.floor(seconds / 60)} min ${seconds % 60} s`;
}
