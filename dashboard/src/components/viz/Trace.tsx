import Link from "next/link";
import type { ReactNode } from "react";

import { STAGES, countFor, describe, markFor, type CaseTrace, type MarkState } from "../../lib/trace";
import s from "./trace.module.css";

/** One mark. Filled: passed. Hollow: ran and failed. Dash: did not run. Purple: repaired. */
export function Mark({ state, title }: { state: MarkState; title?: string }) {
  return <i className={s.mark} data-state={state} title={title} />;
}

/** A stage summarised without per-case data: how many of `total` units to fill, or null if it never ran. */
export type StageSummary = { label: string; filled: number | null; total: number; text: string; repaired?: boolean };

type BlockProps = {
  /** Per-case traces, in pack order. */
  cases?: CaseTrace[];
  /** Used when the source has no per-case data: left-packed units per stage. */
  summary?: StageSummary[];
  /** "row" sits inside a list of reviewers; "hero" is the large block on a run page. */
  size?: "row" | "hero";
  /** Link target for each case column (hero size). */
  caseHref?: (trace: CaseTrace) => string;
  showLocalized?: boolean;
};

/**
 * Stages as rows, cases as columns, one mark per cell. The depth of solid ink in a
 * column is how far that case got. Counts are printed at the end of every row, so
 * the figure never asks the reader to estimate from ten squares.
 */
export function TraceBlock({ cases, summary, size = "row", caseHref, showLocalized = false }: BlockProps) {
  if (cases?.length) {
    const n = cases.length;
    const style = { "--n": n } as React.CSSProperties;
    return (
      <div className={s.block} data-size={size} style={style}>
        <p className="ui-visually-hidden">{describe(cases)}</p>
        {size === "hero" ? (
          <div aria-hidden={caseHref ? undefined : true} className={s.heads}>
            <span />
            <span className={s.cells}>
              {cases.map((trace, index) => {
                const label = String(index + 1).padStart(2, "0");
                return caseHref ? (
                  <Link href={caseHref(trace)} key={trace.id} title={trace.title ?? trace.id}>
                    {label}
                    <span className="ui-visually-hidden">: {trace.title ?? trace.id}</span>
                  </Link>
                ) : (
                  <span key={trace.id}>{label}</span>
                );
              })}
            </span>
            <span />
          </div>
        ) : null}
        {STAGES.map((stage) => (
          <div aria-hidden="true" className={s.row} data-last={stage === "Repaired" ? "" : undefined} key={stage}>
            <span className={s.label}>{stage}</span>
            <span className={s.cells}>
              {cases.map((trace) => (
                <Mark key={trace.id} state={markFor(trace, stage)} title={`${trace.title ?? trace.id}: ${stage.toLowerCase()}`} />
              ))}
            </span>
            <span className={s.count}>
              {countFor(cases, stage)}
              {stage === "Detected" && showLocalized && cases.some((trace) => trace.localized != null)
                ? ` · ${cases.filter((trace) => trace.localized).length} localized`
                : ""}
            </span>
          </div>
        ))}
      </div>
    );
  }

  if (summary?.length) {
    return (
      <div className={s.block} data-size={size} style={{ "--n": summary[0].total } as React.CSSProperties}>
        <p className="ui-visually-hidden">{summary.map((stage) => `${stage.label} ${stage.text}`).join(", ")}.</p>
        {summary.map((stage, index) => (
          <div aria-hidden="true" className={s.row} data-last={index === summary.length - 1 ? "" : undefined} key={stage.label}>
            <span className={s.label}>{stage.label}</span>
            <span className={s.cells}>
              {Array.from({ length: stage.total }, (_, i) => (
                <Mark
                  key={i}
                  state={stage.filled == null ? "unknown" : i < stage.filled ? (stage.repaired ? "repaired" : "pass") : stage.repaired ? "none" : "fail"}
                />
              ))}
            </span>
            <span className={s.count}>{stage.text}</span>
          </div>
        ))}
      </div>
    );
  }
  return <p className={s.none}>No stages recorded</p>;
}

/**
 * Repaired cases on a 0 to n axis: a tick for every attainable count, the 95%
 * interval as a capped rule, the repaired count as a square and the detected count
 * as a ring. The dashed span between ring and square is the gap.
 */
export function IntervalRule({
  repaired,
  detected,
  total,
  low,
  high,
  percent = false,
}: {
  repaired: number | null;
  detected: number | null;
  total: number;
  low?: number | null;
  high?: number | null;
  /**
   * For a source that records rates but no counts: `repaired` and `detected` are
   * whole percentages, `total` is ignored and the axis runs from 0% to 100%.
   */
  percent?: boolean;
}) {
  const n = percent ? 100 : Math.max(1, total);
  const at = (value: number) => `${Math.max(0, Math.min(1, value)) * 100}%`;
  const ticks = n <= 20 ? Array.from({ length: n + 1 }, (_, k) => k / n) : [0, 0.25, 0.5, 0.75, 1];
  const label = percent
    ? repaired == null
      ? "Repaired rate not measured"
      : `${repaired} percent of execution-backed cases repaired` + (detected != null ? `, detection recall ${detected} percent` : "")
    : repaired == null
      ? "Repaired count not measured"
      : `${repaired} of ${total} repaired` +
        (low != null && high != null ? `, 95% interval ${Math.round(low * 100)} to ${Math.round(high * 100)} percent` : "") +
        (detected != null ? `, ${detected} of ${total} detected` : "");
  return (
    <div aria-label={label} className={s.rule} role="img">
      <div className={s.axis}>
        {ticks.map((tick) => (
          <i className={s.tick} key={tick} style={{ left: at(tick) }} />
        ))}
        {repaired != null && detected != null && detected > repaired ? (
          <i className={s.gap} style={{ left: at(repaired / n), width: at((detected - repaired) / n) }} />
        ) : null}
        {low != null && high != null ? <i className={s.whisker} style={{ left: at(low), width: at(high - low) }} /> : null}
        {detected != null ? <i className={s.ring} style={{ left: at(detected / n) }} /> : null}
        {repaired != null ? <i className={s.point} data-zero={repaired === 0 ? "" : undefined} style={{ left: at(repaired / n) }} /> : null}
      </div>
      <div aria-hidden="true" className={s.scale}>
        <span>{percent ? "0%" : 0}</span>
        <span>{percent ? "50%" : n % 2 === 0 ? n / 2 : ""}</span>
        <span>{percent ? "100%" : n}</span>
      </div>
    </div>
  );
}

export type ReviewerRow = {
  id: string;
  /** Spec id, e.g. control:keyword_gamer. */
  name: string;
  /** Second identity line: mode, pack, run time. */
  meta?: string;
  /** Trust in words, with the state its mark should show. */
  trust?: { state: MarkState; text: string; detail?: ReactNode };
  href?: string;
  cases?: CaseTrace[];
  summary?: StageSummary[];
  repaired: number | null;
  detected: number | null;
  total: number;
  low?: number | null;
  high?: number | null;
  /** Printed beside the interval, e.g. "0/10 · 0–28%". */
  result: string;
  note?: string;
  /** The source records rates, not counts: draw the rule on a 0% to 100% axis. */
  percent?: boolean;
  /** Rank under the current ordering, or null where the ranked value is missing. Ties share a rank. */
  rank?: number | null;
  tied?: boolean;
};

/**
 * Reviewers as rows: who it is, how far each case got, and the repaired count with
 * its interval on a shared axis. Ranked rows show ties with the same numeral.
 */
export function ReviewerRows({ rows, ranked = false }: { rows: ReviewerRow[]; ranked?: boolean }) {
  if (!rows.length) return null;
  return (
    <ol className={s.rows} data-ranked={ranked ? "" : undefined}>
      {rows.map((row) => {
        return (
          <li className={s.reviewer} key={row.id}>
            {ranked ? (
              <span className={s.rank} data-tied={row.tied ? "" : undefined}>
                <span className="ui-visually-hidden">Rank </span>
                {row.rank ?? "–"}
                {row.tied ? <span className="ui-visually-hidden"> (tied)</span> : null}
              </span>
            ) : null}
            <div className={s.identity}>
              <p className={s.name}>{row.href ? <Link href={row.href}>{row.name}</Link> : row.name}</p>
              {row.meta ? <p className={s.meta}>{row.meta}</p> : null}
              {row.trust ? (
                row.trust.detail ? (
                  <details className={s.trust}>
                    <summary>
                      <Mark state={row.trust.state} /> {row.trust.text}
                    </summary>
                    {row.trust.detail}
                  </details>
                ) : (
                  <p className={s.trust}>
                    <Mark state={row.trust.state} /> {row.trust.text}
                  </p>
                )
              ) : null}
            </div>
            <TraceBlock cases={row.cases} summary={row.summary} />
            <div className={s.outcome}>
              <IntervalRule
                detected={row.detected}
                high={row.high}
                low={row.low}
                percent={row.percent}
                repaired={row.repaired}
                total={row.total}
              />
              <p className={s.result}>{row.result}</p>
              {row.note ? <p className={s.note}>{row.note}</p> : null}
            </div>
          </li>
        );
      })}
    </ol>
  );
}

export function TraceLegend({
  withInterval = true,
  whisker = true,
}: {
  /** Show the marks of the interval rule (the detected ring and the interval). */
  withInterval?: boolean;
  /** Leave the interval out where the figure draws none. */
  whisker?: boolean;
}) {
  return (
    <ul className={s.legend}>
      <li>
        <Mark state="pass" /> passed
      </li>
      <li>
        <Mark state="fail" /> failed
      </li>
      <li>
        <Mark state="none" /> did not run
      </li>
      <li>
        <Mark state="repaired" /> repaired
      </li>
      {withInterval ? (
        <>
          <li>
            <i className={s.legendRing} /> detected
          </li>
          {whisker ? (
            <li>
              <i className={s.legendWhisker} /> 95% interval
            </li>
          ) : null}
        </>
      ) : null}
    </ul>
  );
}
