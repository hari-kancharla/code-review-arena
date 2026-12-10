"use client";

import { Children, useState, type ReactNode } from "react";

import f from "./forms.module.css";

/**
 * A list that prints its first `cap` items and puts the rest behind one button,
 * so no list on the page grows without limit.
 */
export function Capped({
  children,
  cap,
  className,
  label,
  noun,
}: {
  /** The list items. */
  children: ReactNode;
  cap: number;
  className?: string;
  /** Names the list for assistive technology. */
  label?: string;
  /** What the items are, e.g. "runs": printed on the button. */
  noun: string;
}) {
  const items = Children.toArray(children);
  const [all, setAll] = useState(false);
  const shown = all ? items : items.slice(0, cap);
  return (
    <>
      <ul aria-label={label} className={className}>
        {shown}
      </ul>
      {items.length > shown.length ? (
        <p className={f.moreRow}>
          <button className={f.more} onClick={() => setAll(true)} type="button">
            Show all {items.length} {noun}
          </button>
          <span>
            {shown.length} of {items.length} shown
          </span>
        </p>
      ) : null}
    </>
  );
}
