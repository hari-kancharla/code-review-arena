"use client";

import { useState, type ReactNode } from "react";

import s from "./viz.module.css";

/** Rows or list items shown before "Show all". The stylesheet hides the rest. */
export const CAP = 12;

/**
 * Wraps a server-rendered table or list and shows its first twelve rows until the
 * reader asks for the rest, so a long list never runs the page on forever. All rows
 * are in the HTML either way; this only decides what is visible. (For a plain list
 * of items built in a client component, see forms/Capped.)
 */
export function CapRows({
  total,
  noun,
  className,
  children,
}: {
  total: number;
  noun: string;
  /** For a list that only shows at some screen sizes, so its control follows it. */
  className?: string;
  children: ReactNode;
}) {
  const [all, setAll] = useState(false);
  const capped = total > CAP && !all;
  return (
    <div className={className ? `${s.capped} ${className}` : s.capped} data-capped={capped ? "" : undefined}>
      {children}
      {capped ? (
        <p className={s.cappedMore}>
          <button onClick={() => setAll(true)} type="button">
            Show all {total} {noun}
          </button>
          <span>
            {CAP} of {total} shown
          </span>
        </p>
      ) : null}
    </div>
  );
}
