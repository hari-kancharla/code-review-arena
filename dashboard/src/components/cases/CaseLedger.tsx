"use client";

import Link from "next/link";
import { Fragment, useState } from "react";

import { Mark } from "../viz/Trace";
import s from "../../app/cases/cases.module.css";
import { CaseId } from "./CaseId";
import { caseHref, count, requirements, severityTally, type Entry, type Pack } from "./model";
import { SeverityMark } from "./SeverityMark";

/** Packs open when the page loads; later packs show their header line only. */
const PACKS_OPEN = 3;
/** Packs listed before "Show more packs". */
const PACKS_PAGE = 12;
/** Lines listed inside one pack before "Show all". */
const LINES_PAGE = 12;
/** A small result set is shown fully open: there is nothing to page through. */
const OPEN_ALL_UNDER = 40;

const two = (n: number) => String(n).padStart(2, "0");

/** Short facts on one line, a middot after each. A line never breaks inside a fact or before a dot. */
export function Dotted({ items }: { items: string[] }) {
  return (
    <>
      {items.map((item, index) => (
        <Fragment key={index}>
          <span className={s.fact}>
            {item}
            {index < items.length - 1 ? " ·" : ""}
          </span>{" "}
        </Fragment>
      ))}
    </>
  );
}

function CaseLine({ entry }: { entry: Entry }) {
  const { item, number } = entry;
  return (
    <li className={s.row}>
      <span className={s.no} data-col="no">
        <span className={s.sr}>Case </span>
        {two(number)}
      </span>
      <Link className={s.id} data-col="id" href={caseHref(item)}>
        <CaseId id={item.id} />
      </Link>
      <span className={s.severity} data-col="severity">
        <SeverityMark severity={item.severity} />
        <span className={s.sr}>Severity </span>
        {item.severity}
      </span>
      <span className={s.title} data-col="title">
        {item.title}
      </span>
      <span className={s.detail}>
        <span className={s.category} data-col="category">
          {item.category}
        </span>
        <span className={s.stack} data-col="stack">
          <Dotted items={item.stack} />
        </span>
      </span>
      <span className={s.reqs} data-col="reqs">
          {requirements(item).map((requirement) => (
            <span key={requirement.key}>
              <Mark state={requirement.on ? "pass" : "none"} title={requirement.text} />
              {requirement.more ? <span aria-hidden="true">{requirement.more}</span> : null}
            <span className={s.sr}>{requirement.text}</span>
          </span>
        ))}
      </span>
      <span aria-hidden="true" className={s.arrow} data-col="arrow">
        →
      </span>
    </li>
  );
}

/**
 * One line of facts about the cases listed for a pack. An open pack shows its tests
 * and validators as marks in their columns, so only a closed one counts them here.
 */
function facts(pack: Pack, open: boolean) {
  const items = pack.entries.map((entry) => entry.item);
  const shown = items.length === pack.total ? count(pack.total, "case") : `${items.length} of ${count(pack.total, "case")}`;
  const mix = severityTally(items).map(([severity, n]) => `${n} ${severity}`);
  if (open) return [shown, ...mix];
  const tests = items.filter((item) => item.execution.run_tests).length;
  const validators = items.filter((item) => item.validation.structural_validators.length > 0).length;
  return [shown, ...mix, `${tests} with tests`, `${validators} with validators`];
}

function PackSection({ pack, open, onToggle }: { pack: Pack; open: boolean; onToggle: () => void }) {
  const [all, setAll] = useState(false);
  const listed = all ? pack.entries : pack.entries.slice(0, LINES_PAGE);
  return (
    <section className={s.pack} data-open={open ? "" : undefined} id={`pack-${pack.id}`}>
      <h2 className={s.packHead}>
        <button aria-controls={`pack-${pack.id}-cases`} aria-expanded={open} onClick={onToggle} type="button">
          <svg aria-hidden="true" className={s.chevron} data-col="no" height="10" viewBox="0 0 10 10" width="10">
            <path d="M2 3.75 5 6.75l3-3" fill="none" stroke="currentColor" strokeWidth="1.4" />
          </svg>
          <span className={s.packTitle}>
            <span className={s.packName}>{pack.id}</span>
            <span className={s.packFacts}>
              <Dotted items={facts(pack, open)} />
            </span>
          </span>
          {open ? (
            <span aria-hidden="true" className={s.heads}>
              <span data-col="category">Category</span>
              <span data-col="severity">Severity</span>
              <span data-col="stack">Stack</span>
              <span className={s.reqs} data-col="reqs">
                <span>Patch</span>
                <span>Tests</span>
                <span>Validators</span>
              </span>
            </span>
          ) : null}
        </button>
      </h2>
      {open ? (
        <div id={`pack-${pack.id}-cases`}>
          <ul className={s.list}>
            {listed.map((entry) => (
              <CaseLine entry={entry} key={entry.item.id} />
            ))}
          </ul>
          {pack.entries.length > listed.length ? (
            <button className={s.more} onClick={() => setAll(true)} type="button">
              Show all {pack.entries.length} cases in {pack.id}
            </button>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}

/**
 * Cases as a catalog grouped by pack. Each pack is one header line with its
 * facts; the first packs are open, the rest open on request. Inside a pack every
 * case is a line on the same columns: number, id, title, category, severity as a
 * weight mark, stack, and a mark each for patch, tests and validators.
 */
export function CaseLedger({ packs }: { packs: Pack[] }) {
  const [toggled, setToggled] = useState<Record<string, boolean>>({});
  const [packLimit, setPackLimit] = useState(PACKS_PAGE);

  const total = packs.reduce((sum, pack) => sum + pack.entries.length, 0);
  const openAll = total <= OPEN_ALL_UNDER;
  const isOpen = (id: string, index: number) => toggled[id] ?? (openAll || index < PACKS_OPEN);
  const shownPacks = packs.slice(0, packLimit);

  if (!packs.length) return null;

  return (
    <div className={s.ledger}>
      <ul aria-label="Marks" className={s.legend}>
        {["critical", "high", "medium", "low"].map((severity) => (
          <li key={severity}>
            <SeverityMark severity={severity} />
            {severity}
          </li>
        ))}
        <li>
          <Mark state="pass" />
          required
        </li>
        <li>
          <Mark state="none" />
          not required
        </li>
        <li className={s.legendOrder}>marks in order: patch, tests, validators</li>
      </ul>
      {shownPacks.map((pack, index) => (
        <PackSection
          key={pack.id}
          onToggle={() => setToggled((state) => ({ ...state, [pack.id]: !isOpen(pack.id, index) }))}
          open={isOpen(pack.id, index)}
          pack={pack}
        />
      ))}
      {packs.length > shownPacks.length ? (
        <p className={s.morePacks}>
          <button className={s.more} onClick={() => setPackLimit((limit) => limit + PACKS_PAGE)} type="button">
            Show {Math.min(PACKS_PAGE, packs.length - shownPacks.length)} more packs
          </button>
          <span>
            {shownPacks.length} of {packs.length} packs shown
          </span>
        </p>
      ) : null}
    </div>
  );
}
