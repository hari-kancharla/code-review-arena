"use client";

import { useDeferredValue, useMemo } from "react";

import s from "../app/cases/cases.module.css";
import type { CaseSummary } from "../lib/api";
import { useUrlState } from "../lib/urlState";
import { CaseLedger, Dotted } from "./cases/CaseLedger";
import { CaseTable } from "./cases/CaseTable";
import { count, severityTally, type Pack } from "./cases/model";
import { severityRank } from "./cases/SeverityMark";
import { Chips, FilterRow, Picker, SearchField, type Option } from "./viz/Filters";
import { ViewSwitch } from "./viz/ViewSwitch";

const DEFAULTS = { q: "", pack: "all", category: "all", severity: "all", stack: "all", validator: "all", patch: "all" };

type Key = keyof typeof DEFAULTS;
type Facet = Exclude<Key, "q">;

/** The values a case has on each filter. A case matches a filter when the chosen value is among them. */
const VALUES: Record<Facet, (item: CaseSummary) => string[]> = {
  pack: (item) => [item.benchmark_set],
  category: (item) => [item.category],
  severity: (item) => [item.severity],
  stack: (item) => item.stack,
  validator: (item) => item.validation.structural_validators,
  patch: (item) => [item.validation.patch_required ? "yes" : "no"],
};
const FACETS = Object.keys(VALUES) as Facet[];

const haystack = (item: CaseSummary) =>
  [item.id, item.title, item.ground_truth_summary, item.benchmark_set, item.category, ...item.stack, ...item.validation.structural_validators]
    .join(" ")
    .toLowerCase();

export function CaseCatalog({ cases }: { cases: CaseSummary[] }) {
  const url = useUrlState(DEFAULTS);
  const query = url.get("q");
  const chosen = {
    pack: url.get("pack"),
    category: url.get("category"),
    severity: url.get("severity"),
    stack: url.get("stack"),
    validator: url.get("validator"),
    patch: url.get("patch"),
  };
  const signature = FACETS.map((key) => chosen[key]).join("|");
  const needle = useDeferredValue(query).trim().toLowerCase();

  const indexed = useMemo(() => cases.map((item) => ({ item, text: haystack(item) })), [cases]);

  const view = useMemo(() => {
    const searched = needle ? indexed.filter((entry) => entry.text.includes(needle)).map((entry) => entry.item) : cases;
    const passes = (item: CaseSummary, skip?: Facet) =>
      FACETS.every((key) => key === skip || chosen[key] === "all" || VALUES[key](item).includes(chosen[key]));
    const filtered = searched.filter((item) => passes(item));
    const keep = new Set(filtered);

    // For each filter: how many cases every choice would leave, given the other filters.
    const facet = (key: Facet) => {
      const pool = searched.filter((item) => passes(item, key));
      const tally = new Map<string, number>();
      for (const item of pool) for (const value of new Set(VALUES[key](item))) tally.set(value, (tally.get(value) ?? 0) + 1);
      return { all: pool.length, tally };
    };

    // Packs keep the order the page fetched them in; a case keeps its number in its pack.
    const packs: Pack[] = [];
    const byId = new Map<string, Pack>();
    for (const item of cases) {
      let pack = byId.get(item.benchmark_set);
      if (!pack) {
        pack = { id: item.benchmark_set, total: 0, entries: [] };
        byId.set(pack.id, pack);
        packs.push(pack);
      }
      pack.total += 1;
      if (keep.has(item)) pack.entries.push({ item, number: pack.total });
    }

    return {
      filtered,
      packs,
      facets: Object.fromEntries(FACETS.map((key) => [key, facet(key)])) as Record<Facet, ReturnType<typeof facet>>,
    };
    // `chosen` is rebuilt on every render; `signature` stands for its values.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [cases, indexed, needle, signature]);

  /** Every value in the catalog for one filter, in a set order. */
  const known = useMemo(() => {
    const collect = (key: Facet) => [...new Set(cases.flatMap(VALUES[key]))];
    return {
      pack: collect("pack"),
      category: collect("category").sort(),
      severity: collect("severity").sort((a, b) => severityRank(b) - severityRank(a) || a.localeCompare(b)),
      stack: collect("stack").sort(),
      validator: collect("validator").sort(),
    };
  }, [cases]);

  /** Short lists show every choice and gray out the empty ones. */
  const chips = (key: Facet, values: string[], labels?: Record<string, string>): Option[] => [
    { value: "all", label: "All", count: view.facets[key].all },
    ...values.map((value) => ({ value, label: labels?.[value] ?? value, count: view.facets[key].tally.get(value) ?? 0 })),
  ];
  /** Long lists leave out the choices that would match nothing. */
  const picks = (key: Facet, values: string[], all: string): Option[] => [
    { value: "all", label: all },
    ...values
      .filter((value) => view.facets[key].tally.has(value) || value === chosen[key])
      .map((value) => ({ value, label: value, count: view.facets[key].tally.get(value) ?? 0 })),
  ];

  const clear = () => (Object.keys(DEFAULTS) as Key[]).forEach((key) => url.set(key, DEFAULTS[key]));

  const shownPacks = view.packs.filter((pack) => pack.entries.length > 0);
  const summary = [
    `${count(view.filtered.length, "case")} in ${count(shownPacks.length, "pack")}`,
    ...severityTally(view.filtered).map(([severity, n]) => `${n} ${severity}`),
  ];

  return (
    <section aria-label="Case catalog" className={s.root}>
      <div aria-label="Filter cases" role="search">
        <FilterRow
          active={url.active - (query ? 1 : 0)}
          count={`${view.filtered.length} of ${count(cases.length, "case")}`}
          search={<SearchField label="Search" onChange={(next) => url.set("q", next)} placeholder="Case, title, stack" value={query} />}
        >
          {/* The chips fill the search line, so the pickers start a line of their own
              at the left edge and an open list always has room to its right. */}
          <div className={s.chipLine}>
            <Chips label="Pack" onChange={(next) => url.set("pack", next)} options={chips("pack", known.pack)} value={chosen.pack} />
            <Chips
              label="Severity"
              onChange={(next) => url.set("severity", next)}
              options={chips("severity", known.severity)}
              value={chosen.severity}
            />
          </div>
          <Picker
            label="Category"
            onChange={(next) => url.set("category", next)}
            options={picks("category", known.category, "All categories")}
            value={chosen.category}
          />
          <Picker label="Stack" onChange={(next) => url.set("stack", next)} options={picks("stack", known.stack, "All stacks")} value={chosen.stack} />
          <Picker
            label="Validator"
            onChange={(next) => url.set("validator", next)}
            options={picks("validator", known.validator, "All validators")}
            value={chosen.validator}
          />
          <Chips
            label="Patch required"
            onChange={(next) => url.set("patch", next)}
            options={chips("patch", ["yes", "no"], { yes: "Yes", no: "No" })}
            value={chosen.patch}
          />
          {url.active ? (
            <button className={s.clear} onClick={clear} type="button">
              Clear filters
            </button>
          ) : null}
        </FilterRow>
      </div>
      {!view.filtered.length ? (
        <p className={s.none}>
          No cases match these filters.{" "}
          <button className={s.clear} onClick={clear} type="button">
            Clear filters
          </button>
        </p>
      ) : (
        <ViewSwitch
          aside={
            <p className={s.summary}>
              <Dotted items={summary} />
            </p>
          }
          figure={<CaseLedger packs={shownPacks} />}
          id="cases"
          label="Cases"
          table={<CaseTable cases={view.filtered} key={`${needle}|${signature}`} />}
        />
      )}
    </section>
  );
}
