import Link from "next/link";
import type { CSSProperties } from "react";

import { STAGES, type CaseTrace } from "../../lib/trace";
import { Mark } from "../viz/Trace";
import kit from "../viz/trace.module.css";

/**
 * The hero trace block for a review-mode run. No patch was asked for, so only the
 * Detected row carries a result; every later stage is drawn as "did not run".
 *
 * TraceBlock cannot draw this: it marks a case without a patch as a failed Patch
 * stage, which is right for patch and full mode and wrong here. This composes the
 * same markup from the kit's own mark and stylesheet, and can be deleted once
 * TraceBlock takes a mode.
 */
export function ReviewBlock({
  cases,
  caseHref,
  showLocalized = false,
}: {
  cases: CaseTrace[];
  caseHref: (trace: CaseTrace) => string;
  showLocalized?: boolean;
}) {
  const n = cases.length;
  const detected = cases.filter((trace) => trace.detected).length;
  const localized = cases.filter((trace) => trace.localized).length;
  return (
    <div className={kit.block} data-size="hero" style={{ "--n": n } as CSSProperties}>
      <p className="ui-visually-hidden">
        Detected {detected} of {n}
        {showLocalized ? `, ${localized} localized` : ""}. Review mode: patch, tests, validators and repair did not run.
      </p>
      <div className={kit.heads}>
        <span />
        <span className={kit.cells}>
          {cases.map((trace, index) => (
            <Link href={caseHref(trace)} key={trace.id} title={trace.title ?? trace.id}>
              {String(index + 1).padStart(2, "0")}
              <span className="ui-visually-hidden">: {trace.title ?? trace.id}</span>
            </Link>
          ))}
        </span>
        <span />
      </div>
      {STAGES.map((stage) => (
        <div aria-hidden="true" className={kit.row} data-last={stage === "Repaired" ? "" : undefined} key={stage}>
          <span className={kit.label}>{stage}</span>
          <span className={kit.cells}>
            {cases.map((trace) => (
              <Mark
                key={trace.id}
                state={stage !== "Detected" ? "none" : trace.detected ? "pass" : "fail"}
                title={`${trace.title ?? trace.id}: ${stage === "Detected" ? "detected" : `${stage.toLowerCase()} did not run`}`}
              />
            ))}
          </span>
          <span className={kit.count}>
            {stage !== "Detected" ? "–" : showLocalized ? `${detected} · ${localized} localized` : detected}
          </span>
        </div>
      ))}
    </div>
  );
}
