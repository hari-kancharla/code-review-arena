import { diffRows } from "../../lib/homeEvidence";
import s from "./DiffView.module.css";

/** Renders a unified diff with added and removed lines marked. */
export function DiffView({ diff, empty = "No patch." }: { diff: string; empty?: string }) {
  const rows = diff.trim() ? diffRows(diff) : [];
  if (!rows.length) return <p className={s.empty}>{empty}</p>;
  return (
    <pre className={s.diff}>
      {rows.map((row, index) => (
        <span className={s.row} data-kind={row.kind} key={index}>
          {row.text || " "}
          {"\n"}
        </span>
      ))}
    </pre>
  );
}
