import { CopyButton } from "../home/CopyButton";
import s from "./casetrace.module.css";
import { shortHash } from "./stages";

/** A digest: first 8 and last 6 characters, the full value on hover, and a copy control. */
export function Hash({ value }: { value: string }) {
  return (
    <span className={`${s.root} ${s.hash}`}>
      <span className={s.hashText} title={value}>
        {shortHash(value)}
      </span>
      <CopyButton className={s.copy} value={value} />
    </span>
  );
}
