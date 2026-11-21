import s from "./SeverityMark.module.css";

/** The CLI's severity scale, lowest first. */
const SCALE = ["low", "medium", "high", "critical"] as const;

/** 1 for low up to 4 for critical; 0 for a value outside the scale. */
export const severityRank = (severity: string) => SCALE.indexOf(severity as (typeof SCALE)[number]) + 1;

/**
 * Severity as weight: four rising bars, filled up to the case's level. It always
 * sits beside the word, so the bars are decoration for a screen reader.
 */
export function SeverityMark({ severity }: { severity: string }) {
  const rank = severityRank(severity);
  return (
    <span aria-hidden="true" className={s.mark}>
      {SCALE.map((step, index) => (
        <i data-on={index < rank ? "" : undefined} key={step} />
      ))}
    </span>
  );
}
