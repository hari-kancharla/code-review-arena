import Link from "next/link";

import { SectionHead } from "./SectionHead";
import s from "./Boundary.module.css";

export type PackRow = { id: string; label: string; cases: number; purpose: string; validation: string };

const IS = [
  {
    title: "A repair gate",
    text: "It runs one reviewer on one pinned case and reports whether the proposed patch passed.",
  },
  {
    title: "Execution-backed",
    text: "Patch application and test runs are execution evidence. Structural validators and concept matching are heuristics and are labeled as heuristics.",
  },
  {
    title: "Auditable",
    text: "Each run records the commit, pack checksum, reviewer config and timings needed to recompute its numbers.",
  },
];

const IS_NOT = [
  {
    title: "A model leaderboard",
    text: "The public corpus is small and authored. The shipped results are controls, not current external agents.",
  },
  {
    title: "Evidence about frontier models",
    text: "Real-world claims need rolling real pull requests, independent adjudication and a pre-registered repeated-trial analysis.",
  },
  {
    title: "A public service",
    text: "The API runs bounded local jobs behind a token. It is not hardened for exposure to the internet.",
  },
];

export function Boundary({ packs }: { packs: PackRow[] }) {
  const total = packs.reduce((sum, pack) => sum + pack.cases, 0);
  return (
    <section aria-labelledby="boundary-title" className={`ui-band ${s.root}`} data-nav-theme="light">
      <div className="ui-container">
        <SectionHead eyebrow="Scope" id="boundary-title" index="07" title="Scope and limits" />

        <div className={s.columns}>
          <div className={s.column}>
            <p className="ui-label">It is</p>
            <ul data-stagger="">
              {IS.map((item) => (
                <li key={item.title}>
                  <i aria-hidden="true" data-kind="is" />
                  <h3>{item.title}</h3>
                  <p>{item.text}</p>
                </li>
              ))}
            </ul>
          </div>
          <div className={s.column}>
            <p className="ui-label">It is not</p>
            <ul data-stagger="">
              {IS_NOT.map((item) => (
                <li key={item.title}>
                  <i aria-hidden="true" data-kind="not" />
                  <h3>{item.title}</h3>
                  <p>{item.text}</p>
                </li>
              ))}
            </ul>
          </div>
        </div>

        <div className={s.packs} data-reveal="">
          <div className={s.packsHead}>
            <p className="ui-label">
              Benchmark packs · {total} cases across {packs.length} packs
            </p>
            <Link className="ui-link" href="/cases">
              Browse the cases <span className="ui-arrow">→</span>
            </Link>
          </div>
          <ul>
            {packs.map((pack) => (
              <li key={pack.id}>
                <span className={s.packName}>{pack.label}</span>
                <span className={s.packCount}>{pack.cases} cases</span>
                <span>{pack.purpose}</span>
                <span className={s.packGates}>{pack.validation}</span>
              </li>
            ))}
          </ul>
        </div>
      </div>
    </section>
  );
}
