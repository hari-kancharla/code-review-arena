"use client";

import Link from "next/link";
import { useMemo, useState } from "react";

import type { RunSummary } from "../../lib/api";
import { reducedMotion } from "../../lib/motion";
import { Mark } from "./Trace";
import s from "./ledger.module.css";

/** Days open when the page loads; older days show their header line only. */
const DAYS_OPEN = 3;
/** Days listed before "Show earlier days". */
const DAYS_PAGE = 14;
/** Lines listed inside one day before "Show all". */
const LINES_PAGE = 12;
/** Runs listed inside one folded burst before "Show all". */
const STACK_PAGE = 24;
/** A small result set is shown fully open: there is nothing to page through. */
const OPEN_ALL_UNDER = 40;
/** Marks drawn in one day's punchcard. */
const PUNCH_MAX = 48;

const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];

// Dates are read from the timestamp text, not through Date: the server and the
// browser then always print the same thing, whatever their time zones.
const dayKey = (iso: string) => iso.slice(0, 10);
const clock = (iso: string) => iso.slice(11, 16);
const dayLabel = (key: string) => `${Number(key.slice(8, 10))} ${MONTHS[Number(key.slice(5, 7)) - 1]} ${key.slice(0, 4)}`;
const dayShort = (key: string) => key.slice(5);

const reviewerOf = (run: RunSummary) => (run.model ? `${run.reviewer}:${run.model}` : run.reviewer);
const scored = (run: RunSummary) => run.validated_case_rate != null || run.detection_f_beta != null;

type Line = { kind: "run"; run: RunSummary } | { kind: "stack"; runs: RunSummary[] };

/**
 * Consecutive runs that recorded no metrics, from the same reviewer on the same
 * pack with the same status, fold into one line. A burst of crashed test runs then
 * takes one row instead of burying the runs that scored.
 */
function fold(runs: RunSummary[]): Line[] {
  const lines: Line[] = [];
  for (const run of runs) {
    const previous = lines[lines.length - 1];
    if (!scored(run) && previous?.kind === "stack") {
      const head = previous.runs[0];
      if (reviewerOf(head) === reviewerOf(run) && head.benchmark_set === run.benchmark_set && head.run_status === run.run_status) {
        previous.runs.push(run);
        continue;
      }
    }
    lines.push(scored(run) ? { kind: "run", run } : { kind: "stack", runs: [run] });
  }
  return lines;
}

/**
 * One run as one mark. A square that fills from the bottom with the share of cases
 * repaired; a dashed outline for a run that finished without validation metrics; a
 * dash for a run that was invalid or failed.
 */
function RunMark({ run }: { run: RunSummary }) {
  if (run.validated_case_rate != null) {
    return (
      <i className={s.runMark} data-kind="scored">
        <i style={{ height: `${Math.max(0, Math.min(1, run.validated_case_rate)) * 100}%` }} />
      </i>
    );
  }
  return <i className={s.runMark} data-kind={run.run_status === "complete" ? "unmeasured" : "stopped"} />;
}

function Evidence({ run }: { run: RunSummary }) {
  const eligible = run.comparability?.eligible;
  return (
    <span className={s.evidence}>
      <Mark state={eligible === true ? "pass" : eligible === false ? "fail" : "unknown"} />
      {eligible === true ? "policy eligible" : eligible === false ? "inspect only" : "trust not recorded"}
    </span>
  );
}

/** What a run that recorded no metrics did get through. */
function progress(run: RunSummary) {
  if (run.eligible_case_count == null) return "No metrics recorded";
  return `${run.completed_case_count ?? 0} of ${run.eligible_case_count} cases completed`;
}

/**
 * The run list records the repaired rate (over cases with an executable gate) and
 * not the count, so the line shows the rate: a strip in tenths and the percentage.
 */
function Result({ run }: { run: RunSummary }) {
  const rate = run.validated_case_rate;
  if (rate != null) {
    const tenths = Math.round(Math.max(0, Math.min(1, rate)) * 10);
    const cases = run.eligible_case_count;
    return (
      <span className={s.result}>
        <span aria-hidden="true" className={s.strip}>
          {Array.from({ length: 10 }, (_, index) => (
            <i data-on={index < tenths ? "" : undefined} key={index} />
          ))}
        </span>
        <span>
          <b>{Math.round(rate * 100)}%</b> repaired
          {cases ? ` · ${cases} ${cases === 1 ? "case" : "cases"}` : ""}
        </span>
      </span>
    );
  }
  if (run.detection_f_beta != null) {
    return (
      <span className={s.result} data-muted="">
        <span>Review only · detection F-beta {run.detection_f_beta.toFixed(2)}</span>
      </span>
    );
  }
  return (
    <span className={s.result} data-muted="">
      <span>{progress(run)}</span>
    </span>
  );
}

function RunLine({ run }: { run: RunSummary }) {
  return (
    <li className={s.row}>
      <time dateTime={run.completed_at}>{clock(run.completed_at)}</time>
      <RunMark run={run} />
      <Link className={s.name} href={`/runs/${run.id}`}>
        {reviewerOf(run)}
      </Link>
      <span className={s.detail}>
        <span className={s.pack}>
          {run.benchmark_set}
          {run.run_status && run.run_status !== "complete" ? ` · ${run.run_status}` : ""}
        </span>
        <Result run={run} />
        <Evidence run={run} />
      </span>
      <span aria-hidden="true" className={s.arrow}>
        →
      </span>
    </li>
  );
}

function StackLine({ runs }: { runs: RunSummary[] }) {
  const [open, setOpen] = useState(false);
  const [all, setAll] = useState(false);
  const head = runs[0];
  const first = clock(runs[runs.length - 1].completed_at);
  const last = clock(head.completed_at);
  const listed = all ? runs : runs.slice(0, STACK_PAGE);
  return (
    <li className={s.stack} data-open={open ? "" : undefined}>
      <button aria-expanded={open} className={s.row} onClick={() => setOpen((state) => !state)} type="button">
        <time>{first === last ? last : `${first}–${last}`}</time>
        <RunMark run={head} />
        <span className={s.name}>
          {reviewerOf(head)} <b className={s.times}>×{runs.length}</b>
        </span>
        <span className={s.detail}>
          <span className={s.pack}>
            {head.benchmark_set}
            {head.run_status && head.run_status !== "complete" ? ` · ${head.run_status}` : ""}
          </span>
          <span className={s.result} data-muted="">
          <span>
            {runs.length} runs ·{" "}
            {head.eligible_case_count == null
              ? "no metrics recorded"
              : runs.every(
                    (run) =>
                      run.completed_case_count === head.completed_case_count && run.eligible_case_count === head.eligible_case_count,
                  )
                ? `${head.completed_case_count ?? 0} of ${head.eligible_case_count} cases completed in each`
                : "no metrics recorded"}
            </span>
          </span>
          <Evidence run={head} />
        </span>
        <svg aria-hidden="true" className={s.chevron} height="10" viewBox="0 0 10 10" width="10">
          <path d="M2 3.75 5 6.75l3-3" fill="none" stroke="currentColor" strokeWidth="1.4" />
        </svg>
      </button>
      {open ? (
        <div className={s.stackBody}>
          <ul>
            {listed.map((run) => (
              <li key={run.id}>
                <time dateTime={run.completed_at}>{clock(run.completed_at)}</time>
                <Link href={`/runs/${run.id}`}>{run.id}</Link>
              </li>
            ))}
          </ul>
          {runs.length > listed.length ? (
            <button className={s.more} onClick={() => setAll(true)} type="button">
              Show all {runs.length}
            </button>
          ) : null}
        </div>
      ) : null}
    </li>
  );
}

function statusCounts(runs: RunSummary[]) {
  const counts = new Map<string, number>();
  for (const run of runs) {
    const status = run.run_status ?? "status unknown";
    counts.set(status, (counts.get(status) ?? 0) + 1);
  }
  return [...counts].sort((a, b) => (a[0] === "complete" ? -1 : b[0] === "complete" ? 1 : b[1] - a[1]));
}

function DaySection({ id, runs, open, onToggle }: { id: string; runs: RunSummary[]; open: boolean; onToggle: () => void }) {
  const [all, setAll] = useState(false);
  const lines = useMemo(() => (open ? fold(runs) : []), [open, runs]);
  const listed = all ? lines : lines.slice(0, LINES_PAGE);
  // Oldest first, so the punchcard reads left to right through the day.
  const punched = runs.slice(0, PUNCH_MAX).reverse();
  return (
    <section className={s.day} data-open={open ? "" : undefined} id={`day-${id}`}>
      <h2 className={s.dayHead}>
        <button aria-controls={`day-${id}-runs`} aria-expanded={open} onClick={onToggle} type="button">
          <svg aria-hidden="true" className={s.chevron} height="10" viewBox="0 0 10 10" width="10">
            <path d="M2 3.75 5 6.75l3-3" fill="none" stroke="currentColor" strokeWidth="1.4" />
          </svg>
          <span className={s.dayName}>{dayLabel(id)}</span>
          <span className={s.dayCounts}>
            {runs.length} {runs.length === 1 ? "run" : "runs"}
            {statusCounts(runs).map(([status, count]) => ` · ${count} ${status}`)}
          </span>
          <span aria-hidden="true" className={s.punch}>
            {runs.length > PUNCH_MAX ? <small>+{runs.length - PUNCH_MAX}</small> : null}
            {punched.map((run) => (
              <RunMark key={run.id} run={run} />
            ))}
          </span>
        </button>
      </h2>
      {open ? (
        <div id={`day-${id}-runs`}>
          <ul className={s.list}>
            {listed.map((line) =>
              line.kind === "run" ? (
                <RunLine key={line.run.id} run={line.run} />
              ) : line.runs.length === 1 ? (
                <RunLine key={line.runs[0].id} run={line.runs[0]} />
              ) : (
                <StackLine key={line.runs[0].id} runs={line.runs} />
              ),
            )}
          </ul>
          {lines.length > listed.length ? (
            <button className={s.more} onClick={() => setAll(true)} type="button">
              Show all {lines.length} lines for {dayLabel(id)}
            </button>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}

/**
 * Runs as a dated ledger. Each day is one header line with a punchcard of its runs;
 * the newest days are open, the rest open on request. Inside a day, every scored
 * run is a line and every burst of unscored runs is one folded line.
 */
export function RunLedger({ runs }: { runs: RunSummary[] }) {
  const days = useMemo(() => {
    const byDay = new Map<string, RunSummary[]>();
    const ordered = [...runs].sort((a, b) => (a.completed_at < b.completed_at ? 1 : -1));
    for (const run of ordered) {
      const key = dayKey(run.completed_at);
      const list = byDay.get(key);
      if (list) list.push(run);
      else byDay.set(key, [run]);
    }
    return [...byDay].map(([id, dayRuns]) => ({ id, runs: dayRuns }));
  }, [runs]);

  const [toggled, setToggled] = useState<Record<string, boolean>>({});
  const [dayLimit, setDayLimit] = useState(DAYS_PAGE);

  const openAll = runs.length <= OPEN_ALL_UNDER;
  const isOpen = (id: string, index: number) => toggled[id] ?? (openAll || index < DAYS_OPEN);
  const shownDays = days.slice(0, dayLimit);
  const eligible = runs.filter((run) => run.comparability?.eligible === true).length;

  const jump = (id: string) => {
    setToggled((state) => ({ ...state, [id]: true }));
    window.requestAnimationFrame(() => {
      document.getElementById(`day-${id}`)?.scrollIntoView({ block: "start", behavior: reducedMotion() ? "auto" : "smooth" });
    });
  };

  if (!runs.length) return null;

  return (
    <div className={s.root}>
      <nav aria-label="Days" className={s.index}>
        <p>Days</p>
        <ol>
          {shownDays.map((day, index) => (
            <li data-open={isOpen(day.id, index) ? "" : undefined} key={day.id}>
              <button onClick={() => jump(day.id)} type="button">
                <span>{dayShort(day.id)}</span>
                <span>{day.runs.length}</span>
              </button>
            </li>
          ))}
        </ol>
        {days.length > shownDays.length ? <p className={s.indexMore}>{days.length - shownDays.length} earlier</p> : null}
      </nav>

      <div className={s.ledger}>
        <p className={s.summary}>
          {runs.length} {runs.length === 1 ? "run" : "runs"} on {days.length} {days.length === 1 ? "day" : "days"}
          {statusCounts(runs).map(([status, count]) => ` · ${count} ${status}`)} · {eligible} policy eligible
        </p>
        <ul aria-label="Run marks" className={s.legend}>
          <li>
            <i className={s.runMark} data-kind="scored">
              <i style={{ height: "60%" }} />
            </i>
            repaired rate, over execution-backed cases
          </li>
          <li>
            <i className={s.runMark} data-kind="unmeasured" />
            finished, repair not measured
          </li>
          <li>
            <i className={s.runMark} data-kind="stopped" />
            invalid or failed
          </li>
        </ul>
        {shownDays.map((day, index) => (
          <DaySection
            id={day.id}
            key={day.id}
            onToggle={() => setToggled((state) => ({ ...state, [day.id]: !isOpen(day.id, index) }))}
            open={isOpen(day.id, index)}
            runs={day.runs}
          />
        ))}
        {days.length > shownDays.length ? (
          <p className={s.moreDays}>
            <button className={s.more} onClick={() => setDayLimit((limit) => limit + DAYS_PAGE)} type="button">
              Show {Math.min(DAYS_PAGE, days.length - shownDays.length)} earlier days
            </button>
            <span>
              {shownDays.length} of {days.length} days shown
            </span>
          </p>
        ) : null}
      </div>
    </div>
  );
}
