import type { CaseSummary } from "../../lib/api";
import { severityRank } from "./SeverityMark";

/** A case with its position in its pack: the same two-digit number the run pages use. */
export type Entry = { item: CaseSummary; number: number };

/** The cases of one pack that pass the filters, and how many the pack holds in all. */
export type Pack = { id: string; total: number; entries: Entry[] };

export const caseHref = (item: CaseSummary) => `/cases/${item.id}?benchmark_set=${item.benchmark_set}`;

export const count = (n: number, noun: string) => `${n} ${noun}${n === 1 ? "" : "s"}`;

/** Severities present in a set of cases with their counts, most severe first. */
export function severityTally(items: CaseSummary[]): [string, number][] {
  const tally = new Map<string, number>();
  for (const item of items) tally.set(item.severity, (tally.get(item.severity) ?? 0) + 1);
  return [...tally].sort((a, b) => severityRank(b[0]) - severityRank(a[0]) || a[0].localeCompare(b[0]));
}

/** What a repair of this case has to get through, as the three marks on a line. */
export function requirements(item: CaseSummary) {
  const validators = item.validation.structural_validators;
  return [
    {
      key: "patch",
      on: item.validation.patch_required,
      more: "",
      text: item.validation.patch_required ? "patch required" : "patch not required",
    },
    {
      key: "tests",
      on: item.execution.run_tests,
      more: "",
      text: item.execution.run_tests ? "tests configured" : "no tests configured",
    },
    {
      key: "validators",
      on: validators.length > 0,
      // One validator is the usual case; a count is printed only when there are more.
      more: validators.length > 1 ? String(validators.length) : "",
      text: validators.length ? `${count(validators.length, "structural validator")}: ${validators.join(", ")}` : "no structural validators",
    },
  ];
}
