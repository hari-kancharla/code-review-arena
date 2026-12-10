"use client";

import Link from "next/link";
import { useState } from "react";

import type { CaseSummary } from "../../lib/api";
import s from "../../app/cases/cases.module.css";
import { CaseId } from "./CaseId";
import { caseHref } from "./model";
import { useScrollable } from "./useScrollable";

/** Rows shown before "Show more". */
const PAGE = 50;

/** The same cases as one flat table: every value as text, nothing folded. */
export function CaseTable({ cases }: { cases: CaseSummary[] }) {
  const [shown, setShown] = useState(PAGE);
  const { ref, scrollable } = useScrollable<HTMLDivElement>();
  return (
    <>
      <div aria-label="Cases table" className={s.tableScroll} ref={ref} role="region" tabIndex={scrollable ? 0 : undefined}>
        <table className={s.table}>
          <caption className={s.sr}>Cases that match the filters, one row per case</caption>
          <thead>
            <tr>
              <th scope="col">Case</th>
              <th scope="col">Pack</th>
              <th scope="col">Category</th>
              <th scope="col">Severity</th>
              <th scope="col">Stack</th>
              <th scope="col">Patch required</th>
              <th scope="col">Tests</th>
              <th scope="col">Structural validators</th>
            </tr>
          </thead>
          <tbody>
            {cases.slice(0, shown).map((item) => {
              const validators = item.validation.structural_validators;
              return (
                <tr key={`${item.benchmark_set}/${item.id}`}>
                  <th className={s.tableCase} scope="row">
                    <Link className={s.tableId} href={caseHref(item)}>
                      {item.id}
                    </Link>
                    <span className={s.tableTitle}>{item.title}</span>
                  </th>
                  <td className={`${s.tableMono} ${s.tableNowrap}`}>{item.benchmark_set}</td>
                  <td className={`${s.tableMono} ${s.tableNowrap}`}>{item.category}</td>
                  <td className={`${s.tableMono} ${s.tableNowrap}`}>{item.severity}</td>
                  <td className={s.tableMono}>{item.stack.join(", ")}</td>
                  <td className={s.tableMono}>{item.validation.patch_required ? "yes" : "no"}</td>
                  <td className={s.tableMono}>{item.execution.run_tests ? "configured" : "none"}</td>
                  <td className={s.tableMono}>
                    {validators.length
                      ? validators.map((name) => (
                          <span className={s.tableLine} key={name}>
                            <CaseId id={name} />
                          </span>
                        ))
                      : "none"}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {cases.length > shown ? (
        <p className={s.morePacks}>
          <button className={s.more} onClick={() => setShown((value) => value + PAGE)} type="button">
            Show {Math.min(PAGE, cases.length - shown)} more
          </button>
          <span>
            {shown} of {cases.length} shown
          </span>
        </p>
      ) : null}
    </>
  );
}
