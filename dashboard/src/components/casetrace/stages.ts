// Turns one case trace into what the page prints: the outcome in the CLI's words,
// the mark and one fact for each stage, and which rail segments the case traveled.
// Every fact is read from the trace response; nothing is estimated.

import { STAGES, markFor, traceFromCase, type MarkState, type StageName } from "../../lib/trace";
import type { RunMode, TraceRecord } from "./types";

const FAILURE_LABELS: Record<string, string> = {
  detection_failed: "Seeded bug was not detected",
  incomplete_bug_detection: "Only some of the seeded bugs were found",
  localization_failed: "Finding was not localized to the expected code",
  patch_required_but_missing: "Patch required but missing",
  patch_apply_failed: "Patch did not apply cleanly",
  patch_unsafe_paths: "Patch referenced a path outside the workspace",
  patch_touched_protected_files: "Patch modified the tests or another protected file",
  tests_failed: "Regression tests did not pass",
  execution_inconclusive: "Tests could not be run to a verdict",
  test_integrity_violation: "The hidden tests changed during the run",
  no_execution_evidence: "No executable gate could confirm the repair",
  structural_validation_failed: "Structural validation failed",
  false_positive: "Unmatched finding exceeded the allowed threshold",
  case_execution_error: "The case stopped on an execution error",
};

/** A failure reason as its code, its sentence, and any detail the engine appended after the code. */
export function failureReason(reason: string): { code: string; label: string; detail: string | null } {
  const cut = reason.indexOf(": ");
  const code = cut > 0 && /^[a-z_]+$/.test(reason.slice(0, cut)) ? reason.slice(0, cut) : reason;
  const detail = code === reason ? null : reason.slice(cut + 2);
  return { code, label: FAILURE_LABELS[code] ?? code.replaceAll("_", " "), detail };
}

/** The error that stopped a case before its stages produced results, if there was one. */
export function caseError(result: TraceRecord): string | null {
  return result.execution_error || result.failure_reasons.find((reason) => reason.startsWith("case_execution_error")) || null;
}

export type Outcome = { state: MarkState; text: string };

/** The outcome in the words the CLI and the run page use. */
export function outcomeOf(result: TraceRecord): Outcome {
  if (caseError(result)) return { state: "unknown", text: "Did not complete" };
  if (result.deterministic_pass === true) return { state: "repaired", text: "Repair passed" };
  if (result.deterministic_pass === false) return { state: "fail", text: "Repair failed" };
  return { state: "none", text: "Not measured" };
}

export const plural = (count: number, word: string) => `${count} ${word}${count === 1 ? "" : "s"}`;

/** "db5fcd03…691041": the first 8 and last 6 characters of a digest. */
export function shortHash(value: string) {
  return value.length > 18 ? `${value.slice(0, 8)}…${value.slice(-6)}` : value;
}

/** True when the text reads as a unified diff the diff renderer can mark up. */
export function isUnifiedDiff(text: string) {
  const head = text.trimStart();
  return head.startsWith("--- ") || head.startsWith("diff ") || head.startsWith("@@");
}

/**
 * Added and removed line counts of a unified diff. Lines are counted inside hunks
 * only, using each hunk header's own line budget, so a removed line that itself
 * starts with "--" is not mistaken for a file header. Null when no hunk parses.
 */
export function patchStats(patch: string): { added: number; removed: number; files: number } | null {
  let added = 0;
  let removed = 0;
  let files = 0;
  let hunks = 0;
  let oldLeft = 0;
  let newLeft = 0;
  for (const line of patch.split("\n")) {
    if (oldLeft > 0 || newLeft > 0) {
      if (line.startsWith("+")) {
        added += 1;
        newLeft -= 1;
      } else if (line.startsWith("-")) {
        removed += 1;
        oldLeft -= 1;
      } else if (!line.startsWith("\\")) {
        oldLeft -= 1;
        newLeft -= 1;
      }
      continue;
    }
    const hunk = /^@@ -\d+(?:,(\d+))? \+\d+(?:,(\d+))? @@/.exec(line);
    if (hunk) {
      hunks += 1;
      oldLeft = hunk[1] == null ? 1 : Number(hunk[1]);
      newLeft = hunk[2] == null ? 1 : Number(hunk[2]);
    } else if (line.startsWith("+++ ")) {
      files += 1;
    }
  }
  return hunks ? { added, removed, files } : null;
}

/** The closing summary line of a pytest run, for example "1 failed, 3 passed in 0.12s". */
export function testSummary(output: string): string | null {
  const lines = output.split("\n");
  for (let index = lines.length - 1; index >= 0; index -= 1) {
    const match = /(\d+ [a-z]+(?:, \d+ [a-z]+)* in \d+(?:\.\d+)?s)/.exec(lines[index]);
    if (match) return match[1];
  }
  return null;
}

/** Which evidence tab holds a stage's record. */
export type TabId = "findings" | "patch" | "tests" | "validators" | "diff" | "scoring" | "response";

export type StageView = {
  name: StageName;
  state: MarkState;
  /** The state in words, for readers who cannot see the mark. */
  word: string;
  fact: string;
  detail?: string;
  tab: TabId | null;
};

/** Whether the case traveled each segment of the rail. Untraveled segments are drawn dashed. */
export type Flow = {
  toApplied: boolean;
  toGates: boolean;
  toTests: boolean;
  toValidators: boolean;
  fromTests: boolean;
  fromValidators: boolean;
  toRepaired: boolean;
};

export type StageModel = {
  stages: StageView[];
  flow: Flow;
  outcome: Outcome;
  /** Set when the case stopped before any stage recorded a result. */
  error: string | null;
  review: boolean;
  /** How many failure reasons the engine recorded. */
  reasons: number;
};

const LINE_MATCH: Record<string, string> = {
  full: "full",
  partial: "partial",
  same_file: "same file, other lines",
  wrong_file: "wrong file",
};

/** The engine's line-match quality in words. */
export const lineMatchLabel = (value: string) => LINE_MATCH[value] ?? value.replaceAll("_", " ");

function firstLine(text: string) {
  return text.split("\n").find((line) => line.trim())?.trim() ?? "";
}

export function buildStages(result: TraceRecord, mode: RunMode): StageModel {
  const outcome = outcomeOf(result);
  const error = caseError(result);
  // Review mode asks for findings only. Without the run, a null verdict says the same.
  const review = mode ? mode === "review" : result.deterministic_pass == null;
  const trace = traceFromCase(result);

  const state = (stage: StageName): MarkState => {
    if (error) return "unknown";
    if (review && stage !== "Detected") return "none";
    return markFor(trace, stage);
  };
  const marks = Object.fromEntries(STAGES.map((stage) => [stage, state(stage)])) as Record<StageName, MarkState>;

  const matched = result.scored_findings.find((item) => item.is_true_positive)?.finding;
  const findings = result.scored_findings.length;
  const stats = result.raw_suggested_patch ? patchStats(result.raw_suggested_patch) : null;
  const touched = result.touched_files.length;
  const validators = result.validator_results;
  const validatorsPassed = validators.filter((item) => item.passed).length;
  const firstFailedValidator = validators.find((item) => !item.passed);
  const reasons = result.failure_reasons;

  const view = (name: StageName): StageView => {
    const mark = marks[name];
    if (mark === "unknown") {
      return { name, state: mark, word: "not recorded", fact: "not recorded", tab: null };
    }
    switch (name) {
      case "Detected":
        return mark === "pass"
          ? {
              name,
              state: mark,
              word: "detected",
              fact: matched ? `matched ${matched.file}:${matched.line_start}-${matched.line_end}` : "seeded bug matched",
              detail: `line match: ${lineMatchLabel(result.line_match)}`,
              tab: "findings",
            }
          : {
              name,
              state: mark,
              word: "not detected",
              fact: !findings
                ? "no findings returned"
                : result.bugs_total != null
                  ? `${result.bugs_matched ?? 0} of ${result.bugs_total} seeded ${result.bugs_total === 1 ? "bug" : "bugs"} matched`
                  : "seeded bug not matched",
              detail: findings ? `${plural(findings, "finding")} returned` : undefined,
              tab: "findings",
            };
      case "Patch":
        if (mark === "pass") {
          const files = touched || stats?.files || 0;
          return {
            name,
            state: mark,
            word: "proposed",
            fact: stats ? `+${stats.added} -${stats.removed}${files ? ` in ${plural(files, "file")}` : ""}` : "proposed",
            tab: "patch",
          };
        }
        return mark === "none"
          ? { name, state: mark, word: "not requested", fact: "not requested in review mode", tab: "patch" }
          : { name, state: mark, word: "not proposed", fact: "none proposed", tab: "patch" };
      case "Applied":
        if (mark === "pass") {
          return { name, state: mark, word: "applied", fact: touched ? `applied to ${plural(touched, "file")}` : "applied", tab: "patch" };
        }
        if (mark === "fail") {
          return {
            name,
            state: mark,
            word: "did not apply",
            fact: (result.patch_error && firstLine(result.patch_error)) || "did not apply",
            tab: "patch",
          };
        }
        return { name, state: mark, word: "did not run", fact: "no patch to apply", tab: "patch" };
      case "Tests": {
        if (mark === "none") {
          return {
            name,
            state: mark,
            word: "did not run",
            fact: reasons.includes("execution_inconclusive") ? "no verdict" : result.patch_applied ? "did not run" : "no patch to test",
            tab: "tests",
          };
        }
        const summary = testSummary(result.test_stdout_tail || "");
        const count = result.junit_test_count;
        return {
          name,
          state: mark,
          word: mark === "pass" ? "passed" : "failed",
          fact: summary ?? (mark === "pass" ? "passed" : "failed"),
          detail: count != null ? `${plural(count, "test")} in the JUnit report` : undefined,
          tab: "tests",
        };
      }
      case "Validators":
        if (mark === "none") {
          return { name, state: mark, word: "did not run", fact: "none ran", tab: "validators" };
        }
        return {
          name,
          state: mark,
          word: mark === "pass" ? "passed" : "failed",
          fact: validators.length ? `${validatorsPassed} of ${validators.length} passed` : mark === "pass" ? "passed" : "failed",
          detail: firstFailedValidator?.name,
          tab: "validators",
        };
      case "Repaired":
        if (mark === "repaired") {
          return {
            name,
            state: mark,
            word: "repaired",
            fact: "Repair passed",
            detail: result.repair_confidence ? `repair confidence: ${result.repair_confidence}` : undefined,
            tab: null,
          };
        }
        if (review) return { name, state: mark, word: "not measured", fact: "Not measured", detail: "review mode", tab: null };
        return {
          name,
          state: mark,
          word: "not repaired",
          fact: outcome.text,
          detail: reasons.length
            ? `${failureReason(reasons[0]).code}${reasons.length > 1 ? ` and ${reasons.length - 1} more` : ""}`
            : undefined,
          tab: null,
        };
    }
  };

  const ran = (stage: StageName) => marks[stage] !== "none" && marks[stage] !== "unknown";
  return {
    stages: STAGES.map(view),
    flow: {
      toApplied: ran("Applied"),
      toGates: ran("Tests") || ran("Validators"),
      toTests: ran("Tests"),
      toValidators: ran("Validators"),
      fromTests: marks.Tests === "pass",
      fromValidators: marks.Validators === "pass",
      toRepaired: marks.Repaired === "repaired",
    },
    outcome,
    error,
    review,
    reasons: reasons.length,
  };
}
