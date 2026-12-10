import Link from "next/link";

import { trustReasonLabel, type ComparisonSide } from "../../lib/api";
import { intervalText, type MarkState } from "../../lib/trace";
import { IntervalRule, Mark } from "../viz/Trace";
import type { SideSummary } from "./model";
import s from "./compare.module.css";

type Row = { label: string; side: ComparisonSide; summary: SideSummary };

/**
 * One row per run: who it is and how far it is trusted, one mark per case, and the
 * repaired count with its interval. Both rules sit in the same column, so they read
 * against one axis.
 */
export function SideRows({ rows }: { rows: Row[] }) {
  // One printed scale serves both rules when they count the same number of cases.
  const shared = rows.length > 1 && rows.every((row) => row.summary.total === rows[0].summary.total);
  return (
    <div className={s.sides} data-shared={shared ? "" : undefined}>
      {rows.map((row) => (
        <SideRow key={row.label} {...row} />
      ))}
    </div>
  );
}

function SideRow({ label, side, summary }: Row) {
  const trust = trustOf(side);
  const { total, repaired, detected, missed } = summary;
  const sameCases = summary.intervalCases == null;
  return (
    <div className={s.side}>
      <p className={s.role}>{label}</p>
      <div className={s.identity}>
        <p className={s.name}>
          <Link href={`/runs/${side.run_id}`}>
            {side.model && side.model !== "default" ? `${side.reviewer}:${side.model}` : side.reviewer}
          </Link>
        </p>
        <p className={s.meta}>
          {side.benchmark_set} · {side.mode} · {side.execution_backend}
        </p>
        <p className={s.meta}>{side.pack_checksum ? `pack ${side.pack_checksum.slice(0, 12)}` : "pack digest missing"}</p>
        {side.trust.reasons.length ? (
          <details className={s.trust}>
            <summary>
              <Mark state={trust.state} /> {trust.text}
            </summary>
            <ul>
              {side.trust.reasons.map((reason, index) => (
                <li key={`${reason}-${index}`}>{trustReasonLabel(reason)}</li>
              ))}
            </ul>
          </details>
        ) : (
          <p className={s.trust}>
            <Mark state={trust.state} /> {trust.text}
          </p>
        )}
        {side.trust.attestation ? (
          <details className={s.trust}>
            <summary>Runner attestation</summary>
            <p>
              {side.trust.attestation.ok
                ? `Signature valid for ${side.trust.attestation.key_id}; test semantics remain candidate-influenced.`
                : side.trust.attestation.reasons.join(", ")}
            </p>
          </details>
        ) : null}
      </div>
      {total ? (
        <>
          <div className={s.outcome}>
            <span
              aria-label={`${repaired} repaired, ${detected - repaired} detected and not repaired, ${missed} missed`}
              className={s.marks}
              role="img"
            >
              {summary.marks.map((mark) => (
                <Mark key={mark.id} state={mark.state} title={mark.title} />
              ))}
            </span>
            <span className={s.count}>
              {repaired}/{total}
              <span className="ui-visually-hidden"> repaired</span>
            </span>
            <span className={s.interval}>
              {sameCases || summary.low == null || summary.high == null
                ? intervalText(summary.low, summary.high)
                : `${intervalText(summary.low, summary.high)} of ${summary.intervalCases} execution-backed`}
            </span>
          </div>
          <div className={s.rule}>
            <IntervalRule
              detected={detected}
              high={sameCases ? summary.high : null}
              low={sameCases ? summary.low : null}
              repaired={repaired}
              total={total}
            />
          </div>
        </>
      ) : (
        <p className={s.absent}>No cases recorded</p>
      )}
    </div>
  );
}

/** Trust in words, with the mark that stands for it. The wording is the page's own. */
function trustOf(side: ComparisonSide): { state: MarkState; text: string } {
  if (side.trust.official_verified === true) return { state: "pass", text: "Independently verified" };
  if (side.trust.attestation?.ok === true) return { state: "pass", text: "Runner-attested · not official" };
  if (side.trust.eligible) return { state: "pass", text: "Self-reported · policy eligible" };
  return { state: "fail", text: "Inspect only" };
}
