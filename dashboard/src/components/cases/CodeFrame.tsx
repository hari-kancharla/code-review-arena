"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";

import s from "./CodeFrame.module.css";
import { useScrollable } from "./useScrollable";

/** Lines shown while a long listing is folded. */
const FOLD_TO = 28;
/** A listing only folds when it is clearly longer than that: hiding three lines helps nobody. */
const FOLD_FROM = 36;

function useCopy(text: string) {
  const [copied, setCopied] = useState(false);
  const timer = useRef(0);
  useEffect(() => () => window.clearTimeout(timer.current), []);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
    } catch {
      // The clipboard can be blocked; the text stays selectable.
      return;
    }
    setCopied(true);
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setCopied(false), 1400);
  };
  return { copied, copy };
}

/**
 * The dark frame for a diff or a patch: the file name, a copy button and the
 * listing. A long listing shows its first lines and a control to show the rest;
 * opened, it scrolls inside the frame, so the page never runs on.
 */
export function CodeFrame({
  name,
  text,
  lines,
  what,
  children,
}: {
  /** File name printed on the frame, e.g. pr.diff. */
  name: string;
  /** What the copy button copies. */
  text: string;
  /** Lines in the listing as rendered. */
  lines: number;
  /** The noun for the fold control: "diff" or "patch". */
  what: string;
  children: ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const { copied, copy } = useCopy(text);
  const { ref, scrollable } = useScrollable<HTMLDivElement>();
  const long = lines > FOLD_FROM;
  return (
    <figure className={s.frame} data-theme="dark">
      <figcaption className={s.bar}>
        <span className={s.name}>{name}</span>
        <span className={s.count}>
          {lines} {lines === 1 ? "line" : "lines"}
        </span>
        <button className={s.copy} onClick={copy} type="button">
          <span aria-live="polite">{copied ? "Copied" : "Copy"}</span>
        </button>
      </figcaption>
      <div
        aria-label={name}
        className={s.body}
        data-state={long ? (open ? "open" : "folded") : undefined}
        ref={ref}
        role="region"
        style={{ "--fold": FOLD_TO } as React.CSSProperties}
        tabIndex={scrollable ? 0 : undefined}
      >
        {children}
      </div>
      {long ? (
        <button aria-expanded={open} className={s.fold} onClick={() => setOpen((state) => !state)} type="button">
          {open ? `Show the first ${FOLD_TO} lines` : `Show full ${what}`}
          <span>
            {open ? lines : FOLD_TO} of {lines} lines shown
          </span>
        </button>
      ) : null}
    </figure>
  );
}

/** One command on a dark line with its copy button. */
export function CommandLine({ command }: { command: string }) {
  const { copied, copy } = useCopy(command);
  return (
    <span className={s.command} data-theme="dark">
      <code className={s.commandText}>{command}</code>
      <button className={s.copy} onClick={copy} type="button">
        <span aria-live="polite">{copied ? "Copied" : "Copy"}</span>
      </button>
    </span>
  );
}
