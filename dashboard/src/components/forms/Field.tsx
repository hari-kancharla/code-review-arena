"use client";

import { useId, type KeyboardEvent, type ReactNode } from "react";

import { Picker, type Option } from "../viz/Filters";
import f from "./forms.module.css";

/** A text field with its label above it. Mono for commands and identifiers, sans for prose. */
export function TextField({
  label,
  value,
  onChange,
  hint,
  face = "mono",
  multiline = false,
  rows,
  placeholder,
  maxLength,
  required,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  hint?: ReactNode;
  face?: "mono" | "sans";
  multiline?: boolean;
  rows?: number;
  placeholder?: string;
  maxLength?: number;
  required?: boolean;
}) {
  const id = useId();
  const hintId = `${id}-hint`;
  const shared = {
    "aria-describedby": hint ? hintId : undefined,
    className: f.input,
    "data-face": face,
    id,
    maxLength,
    placeholder,
    required,
    value,
  };
  return (
    <div className={f.field}>
      <label className={f.label} htmlFor={id}>
        {label}
      </label>
      {multiline ? (
        <textarea {...shared} onChange={(event) => onChange(event.target.value)} rows={rows} />
      ) : (
        <input {...shared} onChange={(event) => onChange(event.target.value)} />
      )}
      {hint ? (
        <p className={f.hint} id={hintId}>
          {hint}
        </p>
      ) : null}
    </div>
  );
}

/**
 * The house picker as a form field: full width of its column, with an optional
 * line under it. The picker prints its own label and names its button with it.
 */
export function PickerField({
  label,
  value,
  options,
  onChange,
  hint,
  hintFace,
}: {
  label: string;
  value: string;
  options: Option[];
  onChange: (value: string) => void;
  hint?: ReactNode;
  /** Mono when the line under the picker is an identifier. */
  hintFace?: "mono";
}) {
  // Enter in the picker's type-ahead box narrows or chooses; it must never submit
  // the form the picker sits in.
  const holdEnter = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key === "Enter" && event.target instanceof HTMLInputElement) event.preventDefault();
  };
  return (
    <div className={f.field}>
      <div className={f.pick} onKeyDown={holdEnter}>
        <Picker label={label} onChange={onChange} options={options} value={value} />
      </div>
      {hint ? (
        <p className={f.hint} data-face={hintFace}>
          {hint}
        </p>
      ) : null}
    </div>
  );
}

/** Stands in for a picker that has nothing to choose from yet. */
export function StaticField({ label, busy = false, children }: { label: string; busy?: boolean; children: ReactNode }) {
  return (
    <div className={f.field}>
      <span className={f.label}>{label}</span>
      <span aria-busy={busy || undefined} className={f.static}>
        {children}
      </span>
    </div>
  );
}

/** One on or off choice: a square that fills, with its label beside it. */
export function CheckField({
  label,
  checked,
  onChange,
  hint,
}: {
  label: string;
  checked: boolean;
  onChange: (checked: boolean) => void;
  hint?: ReactNode;
}) {
  const hintId = useId();
  return (
    <div className={f.field}>
      <label className={f.check}>
        <input
          aria-describedby={hint ? hintId : undefined}
          checked={checked}
          className={f.box}
          onChange={(event) => onChange(event.target.checked)}
          type="checkbox"
        />
        {label}
      </label>
      {hint ? (
        <p className={f.hint} id={hintId}>
          {hint}
        </p>
      ) : null}
    </div>
  );
}
