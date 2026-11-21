import { Finding } from "../lib/api";
import type { MarkState } from "../lib/trace";
import { withBreaks } from "./casetrace/breaks";
import { CodeFrame } from "./casetrace/CodeFrame";
import s from "./casetrace/casetrace.module.css";
import { isUnifiedDiff } from "./casetrace/stages";
import { DiffView } from "./home/DiffView";
import { Mark } from "./viz/Trace";

/**
 * One reviewer finding as a ruled entry: how it was scored and where it points on
 * the left, what it says on the right. Filled mark: matched the seeded bug. Purple:
 * matched and the repair was validated. Hollow: unmatched. Dash: acceptable, not scored.
 */
export function FindingCard({
  finding,
  truePositive,
  neutral,
  reason,
  evidenceStatus,
}: {
  finding: Finding;
  truePositive: boolean;
  neutral: boolean;
  reason: string | null;
  evidenceStatus: string | null;
}) {
  const state: MarkState = neutral ? "none" : truePositive ? (evidenceStatus === "repair_validated" ? "repaired" : "pass") : "fail";
  const label = neutral ? "Acceptable finding" : truePositive ? "Matched bug" : "Unmatched";
  const proposal = finding.suggested_patch || finding.replacement_code;
  return (
    <article aria-label={finding.title} className={`${s.root} ${s.finding}`}>
      <div className={s.findingAside}>
        <p className={s.verdict}>
          <Mark state={state} />
          {label}
        </p>
        <dl className={s.findingFacts}>
          {!neutral && !truePositive && reason ? (
            <div>
              <dt>reason</dt>
              <dd>{reason}</dd>
            </div>
          ) : null}
          <div>
            <dt>where</dt>
            <dd>
              {withBreaks(finding.file)}:{finding.line_start}-{finding.line_end}
            </dd>
          </div>
          <div>
            <dt>severity</dt>
            <dd>{finding.severity}</dd>
          </div>
          <div>
            <dt>confidence</dt>
            <dd>{finding.confidence.toFixed(2)}</dd>
          </div>
          {evidenceStatus ? (
            <div>
              <dt>evidence</dt>
              <dd>{evidenceStatus.replaceAll("_", " ")}</dd>
            </div>
          ) : null}
        </dl>
      </div>
      <div className={s.findingBody}>
        <p className={s.findingTitle}>{finding.title}</p>
        <p className={s.findingSummary}>{finding.summary}</p>
        <dl className={s.findingText}>
          <div>
            <dt>Evidence</dt>
            <dd>{finding.evidence || "None supplied."}</dd>
          </div>
          <div>
            <dt>Suggested fix</dt>
            <dd>{finding.suggested_fix ?? "None supplied."}</dd>
          </div>
        </dl>
        {proposal ? (
          <details className={s.more}>
            <summary>Advisory proposal (not the applied repair)</summary>
            <div className={s.moreBody}>
              {finding.suggested_patch ? (
                <CodeFrame label="suggested_patch" short text={finding.suggested_patch} what="patch">
                  {isUnifiedDiff(finding.suggested_patch) ? (
                    <DiffView diff={finding.suggested_patch} />
                  ) : (
                    <pre className={s.raw}>{finding.suggested_patch}</pre>
                  )}
                </CodeFrame>
              ) : null}
              {finding.replacement_code ? (
                <CodeFrame label="replacement_code" short text={finding.replacement_code} what="code">
                  <pre className={s.raw}>{finding.replacement_code}</pre>
                </CodeFrame>
              ) : null}
              {finding.patch_confidence != null ? <p className={s.note}>Patch confidence: {finding.patch_confidence.toFixed(2)}</p> : null}
            </div>
          </details>
        ) : null}
      </div>
    </article>
  );
}
