"use client";

import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";

import type { MarkState } from "../../lib/trace";
import { Mark } from "./Trace";
import s from "./viz.module.css";

export type Option = {
  value: string;
  label: string;
  /** How many rows this choice would leave. Printed after the label. */
  count?: number;
  /** The mark this choice stands for in the figure, so the legend and the filter are one thing. */
  mark?: MarkState;
};

/** Lists longer than this move behind one button instead of growing the row. */
const CHIP_LIMIT = 6;
/** Pickers longer than this get a box to type in. */
const TYPE_AHEAD_FROM = 9;

/** A short list of choices, all visible at once. Long lists fall back to a picker. */
export function Chips({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value: string;
  options: Option[];
  onChange: (value: string) => void;
}) {
  if (options.length > CHIP_LIMIT) {
    return <Picker label={label} onChange={onChange} options={options} value={value} />;
  }
  return (
    <div aria-label={label} className={s.filter} role="group">
      <span className={s.filterLabel}>{label}</span>
      <div className={s.chips}>
        {options.map((option) => (
          <button
            aria-pressed={option.value === value}
            disabled={option.count === 0 && option.value !== value}
            key={option.value}
            onClick={() => onChange(option.value)}
            type="button"
          >
            {option.mark ? <Mark state={option.mark} /> : null}
            {option.label}
            {option.count != null ? <span className={s.chipCount}>{option.count}</span> : null}
          </button>
        ))}
      </div>
    </div>
  );
}

/**
 * A longer list behind one button. Opens a panel of options below it; arrow keys
 * move, Enter or click chooses, Escape or an outside click closes. Past a handful
 * of options the panel starts with a box that narrows the list as you type.
 */
export function Picker({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value: string;
  options: Option[];
  onChange: (value: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const [needle, setNeedle] = useState("");
  const [alignEnd, setAlignEnd] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);
  const panelRef = useRef<HTMLDivElement>(null);

  // Opened leftward when the panel would otherwise run past the right edge.
  useLayoutEffect(() => {
    if (!open) {
      setAlignEnd(false);
      return;
    }
    const panel = panelRef.current;
    if (panel && panel.getBoundingClientRect().right > document.documentElement.clientWidth - 8) setAlignEnd(true);
  }, [open]);
  const listId = useId();
  const current = options.find((option) => option.value === value) ?? options[0];
  const typeAhead = options.length >= TYPE_AHEAD_FROM;
  const visible = needle
    ? options.filter((option) => option.label.toLowerCase().includes(needle.trim().toLowerCase()))
    : options;

  const close = (refocus: boolean) => {
    setOpen(false);
    setNeedle("");
    if (refocus) rootRef.current?.querySelector<HTMLElement>("button")?.focus();
  };

  useEffect(() => {
    if (!open) return;
    const onPointer = (event: PointerEvent) => {
      if (!rootRef.current?.contains(event.target as Node)) {
        setOpen(false);
        setNeedle("");
      }
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      setOpen(false);
      setNeedle("");
      rootRef.current?.querySelector<HTMLElement>("button")?.focus();
    };
    window.addEventListener("pointerdown", onPointer);
    window.addEventListener("keydown", onKey);
    // Start in the type-ahead box, or on the current choice so the arrow keys continue from it.
    const first = rootRef.current?.querySelector<HTMLElement>("input") ?? rootRef.current?.querySelector<HTMLElement>('[aria-selected="true"]');
    first?.focus();
    return () => {
      window.removeEventListener("pointerdown", onPointer);
      window.removeEventListener("keydown", onKey);
    };
  }, [open]);

  const move = (delta: number) => {
    const items = [...(rootRef.current?.querySelectorAll<HTMLElement>("[role=option]") ?? [])];
    if (!items.length) return;
    const at = items.indexOf(document.activeElement as HTMLElement);
    items[at === -1 ? (delta > 0 ? 0 : items.length - 1) : (at + delta + items.length) % items.length]?.focus();
  };

  const choose = (next: string, refocus: boolean) => {
    onChange(next);
    close(refocus);
  };

  return (
    <div
      className={s.filter}
      onBlur={(event) => {
        // Tabbing out of an open picker closes it.
        if (open && !event.currentTarget.contains(event.relatedTarget as Node | null)) close(false);
      }}
      ref={rootRef}
    >
      <span className={s.filterLabel}>{label}</span>
      <div className={s.picker} data-align={alignEnd ? "end" : undefined} data-open={open ? "" : undefined}>
        <button
          aria-controls={listId}
          aria-expanded={open}
          aria-haspopup="listbox"
          aria-label={`${label}: ${current?.label ?? ""}`}
          className={s.pickerButton}
          onClick={() => (open ? close(false) : setOpen(true))}
          type="button"
        >
          <span>{current?.label}</span>
          <svg aria-hidden="true" height="10" viewBox="0 0 10 10" width="10">
            <path d="M2 3.75 5 6.75l3-3" fill="none" stroke="currentColor" strokeWidth="1.4" />
          </svg>
        </button>
        {open ? (
          <div className={s.pickerPanel} ref={panelRef}>
            {typeAhead ? (
              <input
                aria-controls={listId}
                aria-label={`Narrow ${label.toLowerCase()}`}
                className={s.pickerSearch}
                onChange={(event) => setNeedle(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === "ArrowDown") {
                    event.preventDefault();
                    move(1);
                  } else if (event.key === "Enter") {
                    // Never submits a surrounding form; takes the first match.
                    event.preventDefault();
                    if (visible.length) choose(visible[0].value, true);
                  }
                }}
                placeholder="Type to narrow"
                type="text"
                value={needle}
              />
            ) : null}
            <ul
              aria-label={label}
              className={s.pickerList}
              id={listId}
              onKeyDown={(event) => {
                const delta = event.key === "ArrowDown" ? 1 : event.key === "ArrowUp" ? -1 : 0;
                if (!delta) return;
                event.preventDefault();
                move(delta);
              }}
              role="listbox"
            >
              {visible.map((option) => (
                <li
                  aria-selected={option.value === value}
                  key={option.value}
                  onClick={() => choose(option.value, false)}
                  onKeyDown={(event) => {
                    if (event.key === "Enter" || event.key === " ") {
                      event.preventDefault();
                      choose(option.value, true);
                    }
                  }}
                  role="option"
                  tabIndex={-1}
                >
                  <span>{option.label}</span>
                  {option.count != null ? <span className={s.chipCount}>{option.count}</span> : null}
                </li>
              ))}
              {!visible.length ? <li className={s.pickerEmpty}>No match</li> : null}
            </ul>
          </div>
        ) : null}
      </div>
    </div>
  );
}

/**
 * Free-text filter: a single ruled line, no box. The field owns what is typed and
 * reports it a moment later, so fast typing never waits on the page's own state.
 */
export function SearchField({
  label,
  value,
  placeholder,
  onChange,
}: {
  label: string;
  value: string;
  placeholder: string;
  onChange: (value: string) => void;
}) {
  const id = useId();
  const [text, setText] = useState(value);
  const sent = useRef(value);
  const timer = useRef(0);

  // Follow the outside value only when it changed for another reason (back button, a reset).
  useEffect(() => {
    if (value === sent.current) return;
    sent.current = value;
    setText(value);
  }, [value]);

  useEffect(() => () => window.clearTimeout(timer.current), []);

  const update = (next: string) => {
    setText(next);
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => {
      sent.current = next;
      onChange(next);
    }, 160);
  };

  return (
    <div className={`${s.filter} ${s.search}`}>
      <label className={s.filterLabel} htmlFor={id}>
        {label}
      </label>
      <input id={id} onChange={(event) => update(event.target.value)} placeholder={placeholder} type="search" value={text} />
    </div>
  );
}

/**
 * One line of filters. On a phone the search stays in view and the other filters
 * sit behind one button that says how many are in use.
 */
export function FilterRow({
  children,
  search,
  count,
  active = 0,
}: {
  children: React.ReactNode;
  /** Kept visible on small screens. */
  search?: React.ReactNode;
  /** e.g. "65 of 200 runs". Announced when it changes. */
  count?: string;
  /** How many filters differ from their default. */
  active?: number;
}) {
  const [open, setOpen] = useState(false);
  const bodyId = useId();
  return (
    <div className={s.filterRow} data-open={open ? "" : undefined}>
      {search}
      <button
        aria-controls={bodyId}
        aria-expanded={open}
        className={s.filterToggle}
        onClick={() => setOpen((state) => !state)}
        type="button"
      >
        Filters
        {active ? <span className={s.chipCount}>{active} on</span> : null}
        <svg aria-hidden="true" height="10" viewBox="0 0 10 10" width="10">
          <path d="M2 3.75 5 6.75l3-3" fill="none" stroke="currentColor" strokeWidth="1.4" />
        </svg>
      </button>
      <div className={s.filterBody} id={bodyId}>
        {children}
      </div>
      {count ? (
        <p aria-live="polite" className={s.filterCount}>
          {count}
        </p>
      ) : null}
    </div>
  );
}
