// What the comparison figure draws, derived from the fields `/runs/compare` already
// returns for each case side. Nothing here is inferred from aggregate rates: a stage
// the payload does not carry is drawn as "unknown".

import type { CaseComparison, ComparisonSide } from "../../lib/api";
import { STAGES, markFor, traceFromCase, type MarkState, type StageName } from "../../lib/trace";

export type CaseSide = NonNullable<CaseComparison["baseline"]>;
export type SideKey = "baseline" | "candidate";

/** How one run ended on one case. "absent" means the run does not contain the case. */
export type Outcome = "repaired" | "detected" | "missed" | "absent";

export const OUTCOME_MARK: Record<Outcome, MarkState> = {
  repaired: "repaired",
  detected: "fail",
  missed: "none",
  absent: "unknown",
};

const OUTCOME_WORDS: Record<Outcome, string> = {
  repaired: "repaired",
  detected: "detected, not repaired",
  missed: "missed",
  absent: "not in this run",
};

/** Row groups, in the order the figure lists them. */
export type Group = "lost" | "gained" | "differs" | "baseline-only" | "candidate-only" | "same";
const GROUP_ORDER: Group[] = ["lost", "gained", "differs", "baseline-only", "candidate-only", "same"];

export type CaseView = {
  item: CaseComparison;
  /** Position in the payload's case order, zero padded: the label shared with the summary marks. */
  number: string;
  marks: Record<SideKey, MarkState[]>;
  outcome: Record<SideKey, Outcome>;
  /** Stages whose mark differs between the runs. Empty when a run lacks the case. */
  differing: StageName[];
  group: Group;
  /** Text equivalent of the whole row. */
  sentence: string;
};

function sideMarks(item: CaseComparison, side: CaseSide | null): MarkState[] {
  if (!side) return STAGES.map(() => "unknown");
  const trace = traceFromCase({
    case_id: item.case_id,
    title: item.title,
    category: item.category,
    bug_found: side.detected,
    correct_line: side.localized,
    patch_provided: side.patch_provided,
    patch_applied: side.patch_applied,
    tests_ran: side.tests_ran,
    tests_passed: side.tests_passed,
    validators_run: side.validators_run,
    validators_passed: side.validators_passed,
    deterministic_pass: side.deterministic_pass,
  });
  // A field missing from the payload is not the same as a gate that failed.
  const recorded: Record<StageName, boolean> = {
    Detected: typeof side.detected === "boolean",
    Patch: typeof side.patch_provided === "boolean",
    Applied: typeof side.patch_provided === "boolean" && typeof side.patch_applied === "boolean",
    Tests: typeof side.tests_ran === "boolean",
    Validators: Array.isArray(side.validators_run),
    Repaired: side.deterministic_pass !== undefined,
  };
  return STAGES.map((stage) => (recorded[stage] ? markFor(trace, stage) : "unknown"));
}

function outcomeOf(side: CaseSide | null): Outcome {
  if (!side) return "absent";
  if (side.deterministic_pass === true) return "repaired";
  return side.detected ? "detected" : "missed";
}

const STAGE_NOUN: Record<StageName, string> = {
  Detected: "detection",
  Patch: "patch",
  Applied: "patch apply",
  Tests: "tests",
  Validators: "validators",
  Repaired: "repair",
};

function joinWords(words: string[]) {
  if (words.length <= 1) return words.join("");
  return `${words.slice(0, -1).join(", ")} and ${words[words.length - 1]}`;
}

function sidePhrase(marks: MarkState[], outcome: Outcome) {
  if (outcome === "absent" || outcome === "repaired") return OUTCOME_WORDS[outcome];
  if (marks.every((mark) => mark === "unknown")) return "stages not recorded";
  const failed = STAGES.filter((stage, index) => stage !== "Repaired" && marks[index] === "fail");
  if (!failed.length) return OUTCOME_WORDS[outcome];
  return `stopped at ${joinWords(failed.map((stage) => STAGE_NOUN[stage]))}`;
}

export function buildCaseViews(cases: CaseComparison[]): CaseView[] {
  const width = Math.max(2, String(cases.length).length);
  return cases.map((item, index) => {
    const marks = { baseline: sideMarks(item, item.baseline), candidate: sideMarks(item, item.candidate) };
    const outcome = { baseline: outcomeOf(item.baseline), candidate: outcomeOf(item.candidate) };
    const inBoth = item.baseline != null && item.candidate != null;
    const differing = inBoth ? STAGES.filter((_, i) => marks.baseline[i] !== marks.candidate[i]) : [];
    const group: Group = !inBoth
      ? item.baseline != null
        ? "baseline-only"
        : "candidate-only"
      : outcome.baseline === "repaired" && outcome.candidate !== "repaired"
        ? "lost"
        : outcome.baseline !== "repaired" && outcome.candidate === "repaired"
          ? "gained"
          : differing.length
            ? "differs"
            : "same";
    const number = String(index + 1).padStart(width, "0");
    return {
      item,
      number,
      marks,
      outcome,
      differing,
      group,
      sentence:
        `Case ${number}, ${item.case_id}: baseline ${sidePhrase(marks.baseline, outcome.baseline)}; ` +
        `candidate ${sidePhrase(marks.candidate, outcome.candidate)}.`,
    };
  });
}

/**
 * Rows that differ, in figure order, and the rows folded away as unchanged. Within a
 * group the rows keep the payload's case order, so their numbers ascend.
 */
export function splitByGroup(views: CaseView[]) {
  const ordered = views
    .map((view, index) => ({ view, index }))
    .sort((left, right) => GROUP_ORDER.indexOf(left.view.group) - GROUP_ORDER.indexOf(right.view.group) || left.index - right.index)
    .map(({ view }) => view);
  return {
    changed: ordered.filter((view) => view.group !== "same"),
    unchanged: ordered.filter((view) => view.group === "same"),
  };
}

/** The differing stages in words. The outcome marks already show a change in the last stage. */
export function changeWords(view: CaseView) {
  if (view.outcome.baseline === "absent" && view.outcome.candidate === "absent") return "";
  if (view.outcome.candidate === "absent") return "only in baseline";
  if (view.outcome.baseline === "absent") return "only in candidate";
  const earlier = view.differing.filter((stage) => stage !== "Repaired");
  if (earlier.length === STAGES.length - 1) return "every stage";
  return (earlier.length ? earlier : view.differing).map((stage) => stage.toLowerCase()).join(", ");
}

export type SideSummary = {
  marks: Array<{ id: string; state: MarkState; title: string }>;
  total: number;
  repaired: number;
  detected: number;
  missed: number;
  /** Recorded 95% interval bounds for the repaired rate, as fractions. */
  low: number | null;
  high: number | null;
  /** How many cases the recorded interval covers, when that is not the number of marks. */
  intervalCases: number | null;
};

export function summarizeSide(views: CaseView[], key: SideKey, side: ComparisonSide): SideSummary {
  const present = views.filter((view) => view.outcome[key] !== "absent");
  const total = present.length;
  const missed = present.filter((view) => view.outcome[key] === "missed").length;
  const eligible = side.metrics?.validated_eligible_case_count ?? null;
  return {
    marks: present.map((view) => ({
      id: view.item.case_id,
      state: OUTCOME_MARK[view.outcome[key]],
      title: `${view.number} ${view.item.case_id}: ${OUTCOME_WORDS[view.outcome[key]]}`,
    })),
    total,
    repaired: present.filter((view) => view.outcome[key] === "repaired").length,
    detected: total - missed,
    missed,
    low: side.metrics?.validated_case_rate_ci_low ?? null,
    high: side.metrics?.validated_case_rate_ci_high ?? null,
    intervalCases: eligible != null && eligible !== total ? eligible : null,
  };
}
