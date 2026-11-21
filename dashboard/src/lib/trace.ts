// The per-case record every figure on the data pages is drawn from: how far one
// case got through the stages. Built from fields the API already returns; nothing
// is inferred from aggregate rates.

export type MarkState = "pass" | "fail" | "none" | "repaired" | "unknown";

export type CaseTrace = {
  id: string;
  title?: string;
  category?: string;
  detected: boolean;
  localized: boolean | null;
  patch: boolean;
  applied: boolean;
  testsRan: boolean;
  testsPassed: boolean | null;
  validatorsRan: boolean;
  validatorsPassed: boolean | null;
  repaired: boolean;
};

/** The shape shared by the run detail endpoint's case results and the recorded evidence. */
type CaseLike = {
  case_id: string;
  title?: string;
  category?: string;
  bug_found?: boolean;
  correct_line?: boolean;
  patch_provided?: boolean;
  patch_applied?: boolean;
  tests_ran?: boolean;
  tests_passed?: boolean | null;
  validators_run?: string[] | boolean;
  validators_passed?: boolean | null;
  deterministic_pass?: boolean | null;
};

export function traceFromCase(c: CaseLike): CaseTrace {
  const validatorsRan = Array.isArray(c.validators_run) ? c.validators_run.length > 0 : Boolean(c.validators_run);
  return {
    id: c.case_id,
    title: c.title,
    category: c.category,
    detected: Boolean(c.bug_found),
    localized: c.correct_line ?? null,
    patch: Boolean(c.patch_provided),
    applied: Boolean(c.patch_applied),
    testsRan: Boolean(c.tests_ran),
    testsPassed: c.tests_passed ?? null,
    validatorsRan,
    validatorsPassed: c.validators_passed ?? null,
    repaired: c.deterministic_pass === true,
  };
}

export const STAGES = ["Detected", "Patch", "Applied", "Tests", "Validators", "Repaired"] as const;
export type StageName = (typeof STAGES)[number];

/**
 * The mark for one case at one stage. A gate that ran and failed is "fail"; a gate
 * that never ran is "none". Tests and validators both run after a patch applies:
 * they are parallel, so one failing does not blank the other.
 */
export function markFor(trace: CaseTrace, stage: StageName): MarkState {
  switch (stage) {
    case "Detected":
      return trace.detected ? "pass" : "fail";
    case "Patch":
      return trace.patch ? "pass" : "fail";
    case "Applied":
      return !trace.patch ? "none" : trace.applied ? "pass" : "fail";
    case "Tests":
      return !trace.testsRan ? "none" : trace.testsPassed ? "pass" : "fail";
    case "Validators":
      return !trace.validatorsRan ? "none" : trace.validatorsPassed ? "pass" : "fail";
    case "Repaired":
      return trace.repaired ? "repaired" : "none";
  }
}

export const countFor = (cases: CaseTrace[], stage: StageName) =>
  cases.filter((trace) => {
    const mark = markFor(trace, stage);
    return mark === "pass" || mark === "repaired";
  }).length;

/** Plain-language summary of a set of traces, for screen readers and captions. */
export function describe(cases: CaseTrace[]) {
  const n = cases.length;
  return (
    `Detected ${countFor(cases, "Detected")} of ${n}, patch proposed ${countFor(cases, "Patch")}, ` +
    `applied ${countFor(cases, "Applied")}, tests passed ${countFor(cases, "Tests")}, ` +
    `validators passed ${countFor(cases, "Validators")}, repaired ${countFor(cases, "Repaired")} of ${n}.`
  );
}

/** 95% Wilson interval for k of n as whole percentages, e.g. "0–28%". */
export function intervalText(low: number | null | undefined, high: number | null | undefined) {
  if (low == null || high == null) return "interval not recorded";
  return `${Math.round(low * 100)}–${Math.round(high * 100)}%`;
}
