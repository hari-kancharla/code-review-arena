"use client";

import { useState, type ReactNode } from "react";

import s from "./casetrace.module.css";

/** Lines shown before the frame is capped and offers "Show full output". */
const CAP_LINES = 22;

/**
 * The dark frame every piece of verbatim output sits in: patch, test output,
 * reviewer response, JSON. Long output is capped to a fixed height with its own
 * scroll, and one control opens it to full length.
 */
export function CodeFrame({
  label,
  meta,
  text,
  what = "output",
  short = false,
  children,
}: {
  /** What the frame holds, printed in its header and used as the region name. */
  label: string;
  /** A short fact printed after the label, for example a line count. */
  meta?: string;
  /** The verbatim text, for the copy control and the line count. */
  text: string;
  /** The noun in "Show full output" and "Copy output". */
  what?: string;
  /** A lower cap, for frames nested inside a list. */
  short?: boolean;
  children: ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const [copied, setCopied] = useState(false);
  const lines = text.replace(/\s+$/, "").split("\n").length;
  const long = lines > (short ? 12 : CAP_LINES);

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1400);
    } catch {
      setCopied(false);
    }
  };

  return (
    <div className={s.frame} data-theme="dark">
      <div className={s.frameHead}>
        <p className={s.frameLabel}>
          {label}
          <span>
            {meta ? `${meta} · ` : ""}
            {lines} {lines === 1 ? "line" : "lines"}
          </span>
        </p>
        <div className={s.frameActions}>
          {long ? (
            <button aria-expanded={open} onClick={() => setOpen((state) => !state)} type="button">
              {open ? "Show less" : `Show full ${what}`}
            </button>
          ) : null}
          <button onClick={copy} type="button">
            {copied ? "Copied" : "Copy"}
            <span className="ui-visually-hidden"> {what}</span>
          </button>
        </div>
      </div>
      <div
        aria-label={label}
        className={s.frameBody}
        data-capped={long && !open ? (short ? "short" : "") : undefined}
        role="region"
        tabIndex={0}
      >
        {children}
      </div>
    </div>
  );
}
