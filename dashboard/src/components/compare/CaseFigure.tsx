"use client";

import Link from "next/link";
import { Fragment, useState } from "react";

import { STAGES, type MarkState } from "../../lib/trace";
import { Mark } from "../viz/Trace";
import { OUTCOME_MARK, changeWords, type CaseView } from "./model";
import s from "./compare.module.css";

/**
 * Every case as two rails of six marks, baseline beside candidate. Rows that differ
 * come first; rows where every stage matches fold into one line.
 */
export function CaseFigure({ changed, unchanged }: { changed: CaseView[]; unchanged: CaseView[] }) {
  // With nothing to list above it, the fold starts open so the figure is not empty.
  const [open, setOpen] = useState(changed.length === 0);
  if (!changed.length && !unchanged.length) return <p className={s.note}>No cases in this comparison.</p>;
  return (
    <div className={s.figure}>
      <p className={s.order}>Stages, left to right: {STAGES.map((stage) => stage.toLowerCase()).join(", ")}.</p>
      <div aria-hidden="true" className={s.cols}>
        <span className={s.colCase}>Case</span>
        <span>
          Baseline
          <StageNames />
        </span>
        <span>
          Candidate
          <StageNames />
        </span>
        <span>Change</span>
      </div>
      {changed.length ? (
        <ul aria-label="Cases that differ" className={s.list}>
          {changed.map((view) => (
            <CaseRow key={view.item.case_id} view={view} />
          ))}
        </ul>
      ) : null}
      {unchanged.length ? (
        <details className={s.fold} onToggle={(event) => setOpen(event.currentTarget.open)} open={open}>
          <summary>
            <span className={s.foldRow}>
              <span aria-hidden="true" className={s.num}>
                …
              </span>
              <span>{unchanged.length} unchanged</span>
              <svg aria-hidden="true" height="10" viewBox="0 0 10 10" width="10">
                <path d="M2 3.75 5 6.75l3-3" fill="none" stroke="currentColor" strokeWidth="1.4" />
              </svg>
            </span>
          </summary>
          <ul aria-label="Unchanged cases" className={s.list}>
            {unchanged.map((view) => (
              <CaseRow key={view.item.case_id} view={view} />
            ))}
          </ul>
        </details>
      ) : null}
    </div>
  );
}

function StageNames() {
  return (
    <span className={s.stages}>
      {STAGES.map((stage) => (
        <span key={stage}>{stage}</span>
      ))}
    </span>
  );
}

function CaseRow({ view }: { view: CaseView }) {
  const { item } = view;
  const words = changeWords(view);
  // The API decides whether a case supports a verdict; without one the cell shows a dash.
  const verdict = item.transition !== "not_comparable";
  return (
    <li className={s.case}>
      <p className="ui-visually-hidden">{view.sentence}</p>
      <span aria-hidden="true" className={s.num}>
        {view.number}
      </span>
      <Link className={s.caseId} href={item.candidate ? item.candidate_evidence_url : item.baseline_evidence_url}>
        <CaseId id={item.case_id} />
      </Link>
      <Rail absent={view.outcome.baseline === "absent"} label="base" marks={view.marks.baseline} />
      <Rail
        absent={view.outcome.candidate === "absent"}
        differs={view.differing}
        label="cand"
        marks={view.marks.candidate}
      />
      <span aria-hidden="true" className={s.change}>
        {verdict ? (
          <span className={s.shift}>
            <Mark state={OUTCOME_MARK[view.outcome.baseline]} />
            <span>→</span>
            <Mark state={OUTCOME_MARK[view.outcome.candidate]} />
          </span>
        ) : (
          <span className={s.shift}>–</span>
        )}
        {words ? <span>{words}</span> : null}
      </span>
    </li>
  );
}

/** A case id that wraps after an underscore instead of in the middle of a word. */
function CaseId({ id }: { id: string }) {
  const parts = id.split("_");
  return (
    <>
      {parts.map((part, index) => (
        <Fragment key={index}>
          {part}
          {index < parts.length - 1 ? (
            <>
              _<wbr />
            </>
          ) : null}
        </Fragment>
      ))}
    </>
  );
}

/**
 * Six marks joined by a line. A candidate mark that differs from the baseline is
 * underlined. A run without the case has no path to draw, so its marks stand alone.
 */
function Rail({
  marks,
  label,
  differs,
  absent,
}: {
  marks: MarkState[];
  label: string;
  differs?: readonly string[];
  absent: boolean;
}) {
  return (
    <span aria-hidden="true" className={s.railCell}>
      <span className={s.railLabel}>{label}</span>
      <span className={s.rail} data-absent={absent ? "" : undefined}>
        {STAGES.map((stage, index) => (
          <span className={s.stop} data-diff={differs?.includes(stage) ? "" : undefined} key={stage}>
            <Mark state={marks[index]} title={`${stage}: ${markWords(stage, marks[index])}`} />
          </span>
        ))}
      </span>
    </span>
  );
}

const MARK_WORDS: Record<MarkState, string> = {
  pass: "passed",
  fail: "failed",
  none: "did not run",
  repaired: "yes",
  unknown: "not recorded",
};

function markWords(stage: string, state: MarkState) {
  return stage === "Repaired" && state === "none" ? "no" : MARK_WORDS[state];
}
