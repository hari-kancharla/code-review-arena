import Link from "next/link";

import { HERO_TRANSCRIPTS } from "../../data/cliTranscripts";
import { evidence } from "../../lib/homeEvidence";
import { GITHUB_URL } from "../chrome/nav";
import { HeroField } from "./HeroField";
import { HeroTerminal } from "./HeroTerminal";
import s from "./Hero.module.css";

const short = (hash: string) => `${hash.slice(0, 10)}…${hash.slice(-6)}`;

/** Where the numbers on this page come from. Stands where a logo row usually goes. */
function Provenance() {
  const reviewers = evidence.reviewers;
  const results = reviewers.reduce((sum, reviewer) => sum + reviewer.cases.length, 0);
  const latest = reviewers.map((reviewer) => reviewer.completed_at).sort().at(-1) ?? "";
  const commit = reviewers[0]?.harness_git_commit ?? "unknown";
  // The runs record whether the Arena checkout had uncommitted changes; say so when it did.
  const dirty = reviewers.some((reviewer) => reviewer.harness_git_dirty === true);
  const facts = [
    { label: "Pack", value: evidence.pack.id, note: `sha256 ${short(evidence.pack.checksum)}`, href: "/cases" },
    { label: "Recorded", value: `${reviewers.length} reviewers`, note: `${results} case results`, href: "/runs" },
    { label: "Arena commit", value: commit, note: dirty ? "with uncommitted changes" : "trusted-local backend", href: "/verify" },
    { label: "Recorded on", value: latest.slice(0, 10), note: "trusted-local backend, all runs local", href: "/leaderboard" },
  ];
  return (
    <ul className={s.strip} data-hero="strip">
      {facts.map((fact) => (
        <li key={fact.label}>
          <Link href={fact.href}>
            <span className="ui-label">{fact.label}</span>
            <b>{fact.value}</b>
            <small>{fact.note}</small>
          </Link>
        </li>
      ))}
    </ul>
  );
}

export function Hero() {
  return (
    <section aria-labelledby="hero-title" className={s.root} data-nav-theme="dark" data-theme="dark">
      <HeroField className={s.field} />
      <div aria-hidden="true" className={s.scrim} />

      <div className={`ui-container ${s.grid}`}>
        <div className={s.copy} data-hero="copy">
          <a className={s.pill} data-hero-text="" href={GITHUB_URL} rel="noreferrer" target="_blank">
            <b>Open source</b>
            <span>MIT license. Runs locally, no credentials.</span>
            <svg aria-hidden="true" height="10" viewBox="0 0 10 10" width="10">
              <path d="M2.5 7.5 7.5 2.5M3.5 2.5h4v4" fill="none" stroke="currentColor" strokeWidth="1.3" />
            </svg>
          </a>

          <h1 className={`ui-display ${s.title}`} data-hero-text="" id="hero-title">
            <span className={s.lineWrap}>
              <span className={s.line}>Test the patch</span>
            </span>
            <span className={s.lineWrap}>
              <span className={`${s.line} ${s.lineDim}`}>an AI reviewer proposes.</span>
            </span>
          </h1>

          <p className={`ui-lead ${s.lead}`} data-hero-text="">
            Code Review Arena applies the patch to a pinned case (a pull request with a seeded bug),
            runs the case’s tests and validators, and reports whether the repair passed.
          </p>

          <div className={s.actions}>
            <Link className="ui-btn ui-btn--accent" data-hero-text="" href="/gate">
              Run a repair gate <span className="ui-arrow">→</span>
            </Link>
            <Link className="ui-btn ui-btn--ghost" data-hero-text="" href="/methodology">
              Read the methodology
            </Link>
          </div>
        </div>

        <div className={s.terminal} data-hero="terminal">
          <HeroTerminal sessions={HERO_TRANSCRIPTS} />
        </div>
      </div>

      <Provenance />
    </section>
  );
}
