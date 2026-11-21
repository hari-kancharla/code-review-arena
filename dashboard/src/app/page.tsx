import Link from "next/link";

import { Boundary } from "../components/home/Boundary";
import { Closing } from "../components/home/Closing";
import { ContactSheet } from "../components/home/ContactSheet";
import { Hero } from "../components/home/Hero";
import { Pipeline } from "../components/home/Pipeline";
import { Quickstart } from "../components/home/Quickstart";
import { Replay } from "../components/home/Replay";
import { ResultsTable } from "../components/home/Results";
import { SectionHead } from "../components/home/SectionHead";
import { Why } from "../components/home/Why";
import sections from "../components/home/sections.module.css";
import { REVIEWER_ROLES, capitalise, evidence, evidenceSummary, numberWord } from "../lib/homeEvidence";

// Case counts mirror each pack's manifest.yaml. They are duplicated here because
// this strip renders without an API, so a pack that gains or loses a case must be
// updated here too; tests/test_dashboard_pack_table.py asserts they agree.
const benchmarkPacks = [
  {
    id: "benchmark_sets/v1",
    label: "v1",
    cases: 9,
    purpose: "Authored baseline cases",
    validation: "review scoring + validation",
  },
  {
    id: "benchmark_sets/audit_v1",
    label: "audit_v1",
    cases: 10,
    purpose: "Authored patch-required audit cases",
    validation: "patch apply + tests + validators",
  },
  {
    id: "benchmark_sets/audit_v2",
    label: "audit_v2",
    cases: 10,
    purpose: "Authored logic-defect cases",
    validation: "patch apply + tests",
  },
];

export default function Home() {
  const caseTotal = benchmarkPacks.reduce((sum, pack) => sum + pack.cases, 0);
  const { reviewerCount, repairAll } = evidenceSummary;

  return (
    <>
      <Hero />
      <Why />
      <Pipeline />

      <section aria-labelledby="replay-title" className={`ui-band ${sections.replay}`} data-nav-theme="light">
        <div className="ui-container">
          <SectionHead
            eyebrow="Reviewer by reviewer"
            id="replay-title"
            index="03"
            title={`One case, ${numberWord(reviewerCount)} reviewers`}
          >
            <p>
              Select a reviewer to see its patch, test output and result. {capitalise(numberWord(repairAll))} of
              the {numberWord(reviewerCount)} repair the bug. Recorded on {evidence.pack.id}.
            </p>
          </SectionHead>
          <Replay
            cases={evidence.pack.cases}
            featured={evidence.featured_case}
            reviewers={evidence.reviewers}
            roles={REVIEWER_ROLES}
          />
        </div>
      </section>

      <ContactSheet caseTotal={caseTotal} packCount={benchmarkPacks.length} />
      <Quickstart />

      <section aria-labelledby="results-title" className={`ui-band ${sections.results}`} data-nav-theme="light">
        <div className="ui-container">
          <SectionHead eyebrow="Results" id="results-title" index="06" title="Recorded results">
            <p>The highest-scoring runs from your local API and from the audit results shipped in this repository.</p>
          </SectionHead>
          <div className={sections.resultsBody} data-reveal="">
            <ResultsTable />
            <div className={sections.resultsLinks}>
              <Link className="ui-link" href="/leaderboard">
                Open the leaderboard <span className="ui-arrow">→</span>
              </Link>
              <Link className="ui-link" href="/compare">
                Compare two runs <span className="ui-arrow">→</span>
              </Link>
              <Link className="ui-link" href="/reports/audit-v1">
                Read the audit report <span className="ui-arrow">→</span>
              </Link>
            </div>
          </div>
        </div>
      </section>

      <Boundary packs={benchmarkPacks} />
      <Closing />
    </>
  );
}
