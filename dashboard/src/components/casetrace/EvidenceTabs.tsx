"use client";

import { useEffect, useRef, useState, type KeyboardEvent, type ReactNode } from "react";

import type { MarkState } from "../../lib/trace";
import { Mark } from "../viz/Trace";
import s from "./casetrace.module.css";

export type EvidenceTab = {
  id: string;
  label: string;
  /** The stage mark this tab's evidence belongs to, with its state in words. */
  mark?: { state: MarkState; word: string };
  /** One short fact printed beside the label. */
  fact?: string;
  panel: ReactNode;
};

const PREFIX = "evidence-";

/**
 * The evidence tabs: a ruled list of tab names beside the open panel on wide
 * screens, a scrolling strip above it on narrow ones. Arrow keys, Home and End move
 * between tabs. The open tab is kept in the address hash, so the stage rail can
 * link to a tab and a copied address reopens it.
 */
export function EvidenceTabs({ tabs, label, heading }: { tabs: EvidenceTab[]; label: string; heading?: ReactNode }) {
  const [active, setActive] = useState(tabs[0]?.id ?? "");
  const [vertical, setVertical] = useState(false);
  const refs = useRef<Array<HTMLButtonElement | null>>([]);

  useEffect(() => {
    const fromHash = () => {
      const id = window.location.hash.slice(1);
      if (!id.startsWith(PREFIX)) return;
      const match = tabs.find((tab) => tab.id === id.slice(PREFIX.length));
      if (match) setActive(match.id);
    };
    fromHash();
    window.addEventListener("hashchange", fromHash);
    return () => window.removeEventListener("hashchange", fromHash);
  }, [tabs]);

  useEffect(() => {
    const wide = window.matchMedia("(min-width: 1024px)");
    const sync = () => setVertical(wide.matches);
    sync();
    wide.addEventListener("change", sync);
    return () => wide.removeEventListener("change", sync);
  }, []);

  const select = (id: string, focus = false) => {
    setActive(id);
    window.history.replaceState(null, "", `#${PREFIX}${id}`);
    if (focus) refs.current[tabs.findIndex((tab) => tab.id === id)]?.focus();
  };

  const onKeyDown = (event: KeyboardEvent<HTMLButtonElement>, index: number) => {
    let next = index;
    if (event.key === "ArrowRight" || event.key === "ArrowDown") next = (index + 1) % tabs.length;
    else if (event.key === "ArrowLeft" || event.key === "ArrowUp") next = (index - 1 + tabs.length) % tabs.length;
    else if (event.key === "Home") next = 0;
    else if (event.key === "End") next = tabs.length - 1;
    else return;
    event.preventDefault();
    select(tabs[next].id, true);
  };

  return (
    <div className={s.tabs}>
      <div className={s.aside}>
        {heading}
        <div aria-label={label} aria-orientation={vertical ? "vertical" : "horizontal"} className={s.tablist} role="tablist">
          {tabs.map((tab, index) => (
            <button
              aria-controls={`${PREFIX}panel-${tab.id}`}
              aria-selected={tab.id === active}
              className={s.tab}
              id={`${PREFIX}${tab.id}`}
              key={tab.id}
              onClick={() => select(tab.id)}
              onKeyDown={(event) => onKeyDown(event, index)}
              ref={(node) => {
                refs.current[index] = node;
              }}
              role="tab"
              tabIndex={tab.id === active ? 0 : -1}
              type="button"
            >
              <span className={s.tabMark}>{tab.mark ? <Mark state={tab.mark.state} /> : null}</span>
              <span className={s.tabLabel}>{tab.label}</span>
              {tab.mark ? <span className="ui-visually-hidden">, {tab.mark.word}</span> : null}
              {tab.fact ? <span className={s.tabFact}>{tab.fact}</span> : null}
            </button>
          ))}
        </div>
      </div>
      <div className={s.panels}>
        {tabs.map((tab) => (
          <div
            aria-labelledby={`${PREFIX}${tab.id}`}
            className={s.panel}
            hidden={tab.id !== active}
            id={`${PREFIX}panel-${tab.id}`}
            key={tab.id}
            role="tabpanel"
            tabIndex={0}
          >
            {tab.panel}
          </div>
        ))}
      </div>
    </div>
  );
}
