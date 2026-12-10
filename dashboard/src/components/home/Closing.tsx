import Link from "next/link";

import { GITHUB_URL } from "../chrome/nav";
import s from "./Closing.module.css";

export function Closing() {
  return (
    <section aria-labelledby="closing-title" className={s.root} data-nav-theme="light">
      <div className={`ui-container ${s.inner}`}>
        <h2 className={`ui-display ${s.title}`} id="closing-title">
          <span data-reveal="line">
            <span>Run a repair gate</span>
          </span>
        </h2>
        <div className={s.side} data-delay="220" data-reveal="">
          <p className="ui-lead">
            Choose a case and a reviewer. One arena run command reports whether the repair passed.
            No account is needed.
          </p>
          <div className={s.actions}>
            <Link className="ui-btn ui-btn--accent" href="/gate">
              Run a repair gate <span className="ui-arrow">→</span>
            </Link>
            <a className="ui-btn ui-btn--ghost" href={GITHUB_URL} rel="noreferrer" target="_blank">
              View on GitHub
            </a>
          </div>
        </div>
      </div>
    </section>
  );
}
