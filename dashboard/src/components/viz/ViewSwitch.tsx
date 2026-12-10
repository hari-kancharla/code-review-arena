"use client";

import { useEffect, useState, type ReactNode } from "react";

import s from "./viz.module.css";

type View = "figure" | "table";

/**
 * Shows a figure by default and the plain table on request. Both are rendered on
 * the server; this only decides which one is visible, and remembers the choice.
 */
export function ViewSwitch({
  id,
  label,
  figure,
  table,
  aside,
}: {
  /** Storage key, so each figure remembers its own setting. */
  id: string;
  /** What the two views show, for the control's accessible name. */
  label: string;
  figure: ReactNode;
  table: ReactNode;
  /** Optional content placed on the same line as the switch (a legend, a note). */
  aside?: ReactNode;
}) {
  const [view, setView] = useState<View>("figure");

  useEffect(() => {
    try {
      if (window.localStorage.getItem(`arena.view.${id}`) === "table") setView("table");
    } catch {
      // Storage can be unavailable (private mode); the default view is fine.
    }
  }, [id]);

  const choose = (next: View) => {
    setView(next);
    try {
      window.localStorage.setItem(`arena.view.${id}`, next);
    } catch {
      // Not remembered this time.
    }
  };

  return (
    <div className={s.switchRoot}>
      <div className={s.switchBar}>
        <div className={s.switchAside}>{aside}</div>
        <div aria-label={`${label}: view`} className={s.segmented} role="group">
          {(["figure", "table"] as const).map((option) => (
            <button aria-pressed={view === option} key={option} onClick={() => choose(option)} type="button">
              {option === "figure" ? "Figure" : "Table"}
            </button>
          ))}
        </div>
      </div>
      <div hidden={view !== "figure"}>{figure}</div>
      <div hidden={view !== "table"}>{table}</div>
    </div>
  );
}
