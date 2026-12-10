import type { ReactNode } from "react";

import s from "./SectionHead.module.css";

/**
 * Section opener used down the home page: a tag, a two-tone headline on the left and
 * a short lead on the right. The headline halves slide up from behind their baselines.
 */
export function SectionHead({
  index,
  eyebrow,
  title,
  dim,
  id,
  children,
  stacked = false,
}: {
  /** Two-digit position of the section on the page, shown in the label. */
  index: string;
  eyebrow: string;
  title: string;
  dim?: string;
  id?: string;
  children?: ReactNode;
  stacked?: boolean;
}) {
  return (
    <header className={s.head} data-stacked={stacked ? "" : undefined}>
      <p className="ui-eyebrow" data-reveal="">
        <span aria-hidden="true">{index}</span>
        {eyebrow}
      </p>
      <div className={s.row}>
        <h2 className={`ui-h2 ${s.title}`} id={id}>
          <span data-reveal="line">
            <span>{title}</span>
          </span>
          {dim ? (
            <span className="ui-dim" data-delay="110" data-reveal="line">
              <span>{dim}</span>
            </span>
          ) : null}
        </h2>
        {children ? (
          <div className={`ui-lead ${s.lead}`} data-delay="200" data-reveal="">
            {children}
          </div>
        ) : null}
      </div>
    </header>
  );
}
