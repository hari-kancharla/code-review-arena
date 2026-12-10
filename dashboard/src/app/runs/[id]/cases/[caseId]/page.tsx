import { notFound } from "next/navigation";
import Link from "next/link";

import { withBreaks } from "../../../../../components/casetrace/breaks";
import { Hash } from "../../../../../components/casetrace/Hash";
import { StageRail } from "../../../../../components/casetrace/StageRail";
import { buildStages, failureReason, plural, type StageModel } from "../../../../../components/casetrace/stages";
import type { TraceRecord } from "../../../../../components/casetrace/types";
import { TraceTabs } from "../../../../../components/TraceTabs";
import { Mark } from "../../../../../components/viz/Trace";
import { CaseTrace, fetchJson, type RunDetail } from "../../../../../lib/api";
import { stamp, safeDecode } from "../../../../../lib/dates";
import s from "./trace.module.css";

export async function generateMetadata({ params }: { params: Promise<{ id: string; caseId: string }> }) {
  const { id, caseId } = await params;
  return { title: `${safeDecode(caseId)} in run ${safeDecode(id)}` };
}

/** Cases listed on the "no result" page before "Show all". */
const CASES_SHOWN = 12;
/** Packs the case catalogue serves (see app/cases/page.tsx). */
const CATALOG_PACKS = ["v1", "audit_v1", "audit_v2"];

export default async function TracePage({ params }: { params: Promise<{ id: string; caseId: string }> }) {
  const { id, caseId } = await params;
  // The trace carries the case record; the run carries who reviewed it, on which pack, in which mode.
  const [trace, runDetail] = await Promise.allSettled([
    fetchJson<CaseTrace>(`/runs/${id}/cases/${caseId}`),
    fetchJson<RunDetail>(`/runs/${id}`),
  ]);
  const run = runDetail.status === "fulfilled" ? runDetail.value : null;

  if (trace.status === "rejected") {
    // The run exists and has no result for this case: say so. Anything else is the route's error page.
    const missing = trace.reason instanceof Error && trace.reason.message.endsWith("404");
    const runMissing = runDetail.status === "rejected" && runDetail.reason instanceof Error && runDetail.reason.message.endsWith("404");
    // Neither the run nor the case exists: the address is wrong.
    if (missing && runMissing) notFound();
    if (!run || !missing) throw trace.reason;
    return <NoResult caseId={decodeURIComponent(caseId)} id={id} run={run} />;
  }

  const result = trace.value as TraceRecord;
  const model = buildStages(result, run?.mode ?? null);
  // The case catalogue serves the shipped packs; other packs have no case page to link to.
  const caseHref = run && CATALOG_PACKS.includes(run.benchmark_set) ? `/cases/${caseId}?benchmark_set=${encodeURIComponent(run.benchmark_set)}` : null;

  return (
    <div className={s.root}>
      <header className={s.head}>
        <p className={s.crumb}>
          <Link href="/runs">Runs</Link> / <Link href={`/runs/${id}`}>{run?.run_id ?? decodeURIComponent(id)}</Link> / Case trace
        </p>
        <h1 className={s.title}>{withBreaks(result.case_id)}</h1>
        <p className={s.outcome}>
          <Mark state={model.outcome.state} />
          {model.outcome.text}
        </p>
        <div className={s.about}>
          {result.title ? <p className={s.caseTitle}>{result.title}</p> : null}
          <p className={s.truth}>
            <span>Ground truth</span>
            {result.ground_truth_summary}
          </p>
        </div>
        <ul className={s.links}>
          <li>
            <Link href={`/runs/${id}`}>Run {run?.run_id ?? decodeURIComponent(id)}</Link>
          </li>
          {caseHref ? (
            <li>
              <Link href={caseHref}>Case page</Link>
            </li>
          ) : null}
        </ul>
        <dl className={s.strip}>
          <div>
            <dt>Reviewer</dt>
            <dd>{run ? reviewerOf(run) : "not available"}</dd>
          </div>
          <div>
            <dt>Pack</dt>
            <dd>{run?.benchmark_set ?? "not available"}</dd>
          </div>
          <div>
            <dt>Mode</dt>
            <dd>{run?.mode ?? "not available"}</dd>
          </div>
          <div>
            <dt>Category</dt>
            <dd>{result.category}</dd>
          </div>
          <div>
            <dt>Severity</dt>
            <dd>{result.severity}</dd>
          </div>
          {result.stack?.length ? (
            <div>
              <dt>Stack</dt>
              <dd>{result.stack.join(", ")}</dd>
            </div>
          ) : null}
          {run ? (
            <div>
              <dt>Completed</dt>
              <dd>
                <time dateTime={run.completed_at}>{stamp(run.completed_at)}</time>
              </dd>
            </div>
          ) : null}
        </dl>
      </header>

      <StageRail model={model} />

      {result.pack_drifted ? <PackDrift result={result} /> : null}
      <FailureReasons model={model} result={result} />

      <div className={s.evidence}>
        <TraceTabs mode={run?.mode ?? null} result={result} />
      </div>
    </div>
  );
}

/* ---- Sections ---------------------------------------------------------------- */

function FailureReasons({ result, model }: { result: TraceRecord; model: StageModel }) {
  const reasons = result.failure_reasons;
  return (
    <section aria-labelledby="reasons-title" className={s.section} id="failure-reasons">
      <h2 id="reasons-title">Failure reasons</h2>
      <div>
        {reasons.length ? (
          <ul className={s.reasons}>
            {reasons.map((reason) => {
              const item = failureReason(reason);
              return (
                <li key={reason}>
                  <Mark state={model.error ? "unknown" : "fail"} />
                  <p className={s.reasonLabel}>{item.label}</p>
                  <p className={s.reasonCode}>{item.code}</p>
                  {item.detail ? <p className={s.reasonDetail}>{item.detail}</p> : null}
                </li>
              );
            })}
          </ul>
        ) : (
          <p className={s.statement}>
            {model.review
              ? "None recorded. Review mode: patch, tests, validators and repair did not run."
              : result.deterministic_pass === true
                ? "None recorded. The repair passed."
                : "None recorded."}
          </p>
        )}
        {result.execution_error ? <p className={s.reasonDetail}>Execution error: {result.execution_error}</p> : null}
      </div>
    </section>
  );
}

function PackDrift({ result }: { result: TraceRecord }) {
  const digests: Array<[string, string | null | undefined, string]> = [
    ["Recorded digest", result.recorded_pack_checksum, "not recorded"],
    ["Current digest", result.current_pack_checksum, "unavailable"],
    ["Recorded snapshot seal", result.recorded_snapshot_manifest_digest, "not recorded"],
    ["Current snapshot seal", result.current_snapshot_manifest_digest, "unavailable"],
  ];
  return (
    <section aria-labelledby="drift-title" className={s.section}>
      <h2 id="drift-title">Pack changed</h2>
      <div>
        <p className={s.statement}>The pack has changed since this run.</p>
        <p className={s.body}>
          The recorded result is still shown. The diff and ground truth are left out because they would come from a different pack
          snapshot.
        </p>
        <dl className={s.digests}>
          {digests.map(([name, value, fallback]) => (
            <div key={name}>
              <dt>{name}</dt>
              <dd>{value ? <Hash value={value} /> : fallback}</dd>
            </div>
          ))}
        </dl>
      </div>
    </section>
  );
}

/** The run exists, and it holds no result for this case. */
function NoResult({ run, id, caseId }: { run: RunDetail; id: string; caseId: string }) {
  const cases = run.case_results;
  const link = (item: RunDetail["case_results"][number]) => (
    <li key={item.case_id}>
      <Link href={`/runs/${id}/cases/${item.case_id}`}>{item.case_id}</Link>
    </li>
  );
  return (
    <div className={s.root}>
      <header className={s.head}>
        <p className={s.crumb}>
          <Link href="/runs">Runs</Link> / <Link href={`/runs/${id}`}>{run.run_id}</Link> / Case trace
        </p>
        <h1 className={s.title}>{withBreaks(caseId)}</h1>
        <p className={s.outcome}>
          <Mark state="unknown" />
          No result recorded
        </p>
        <div className={s.about}>
          <p className={s.caseTitle}>
            Run {run.run_id} holds no result for this case, so there are no stages, findings, patch or test output to show.
          </p>
        </div>
        <ul className={s.links}>
          <li>
            <Link href={`/runs/${id}`}>Run {run.run_id}</Link>
          </li>
          {CATALOG_PACKS.includes(run.benchmark_set) ? (
            <li>
              <Link href={`/cases/${encodeURIComponent(caseId)}?benchmark_set=${encodeURIComponent(run.benchmark_set)}`}>Case page</Link>
            </li>
          ) : null}
        </ul>
        <dl className={s.strip}>
          <div>
            <dt>Reviewer</dt>
            <dd>{reviewerOf(run)}</dd>
          </div>
          <div>
            <dt>Pack</dt>
            <dd>{run.benchmark_set}</dd>
          </div>
          <div>
            <dt>Mode</dt>
            <dd>{run.mode}</dd>
          </div>
          <div>
            <dt>Run status</dt>
            <dd>{run.run_status}</dd>
          </div>
          <div>
            <dt>Completed</dt>
            <dd>
              <time dateTime={run.completed_at}>{stamp(run.completed_at)}</time>
            </dd>
          </div>
        </dl>
      </header>
      <section aria-labelledby="recorded-title" className={s.section}>
        <h2 id="recorded-title">Cases in this run</h2>
        <div>
          {cases.length ? (
            <>
              <p className={s.body}>This run recorded {plural(cases.length, "case result")}.</p>
              <ul className={s.caseLinks}>{cases.slice(0, CASES_SHOWN).map(link)}</ul>
              {cases.length > CASES_SHOWN ? (
                <details className={s.all}>
                  <summary>Show all {cases.length} cases</summary>
                  <ul className={s.caseLinks}>{cases.slice(CASES_SHOWN).map(link)}</ul>
                </details>
              ) : null}
            </>
          ) : (
            <p className={s.statement}>This run recorded no case results.</p>
          )}
        </div>
      </section>
    </div>
  );
}

/* ---- Helpers ------------------------------------------------------------------ */

const reviewerOf = (run: RunDetail) => (run.model && run.model !== "default" ? `${run.reviewer}:${run.model}` : run.reviewer);
