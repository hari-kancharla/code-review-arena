import Link from "next/link";

import { Hash } from "../../../components/casetrace/Hash";
import { SectionIndex } from "../../../components/chrome/SectionIndex";
import { CodeBlock } from "../../../components/CodeBlock";
import { ComparisonNavigation } from "../../../components/ComparisonNavigation";
import { PageHeader } from "../../../components/PageHeader";
import { Mark } from "../../../components/viz/Trace";
import { fetchReviewPilot, pilotSourceLabel, reviewSourceLabel, type ReviewRow, type ReviewSide, type ReviewTrial } from "../../../lib/reviewPilot";
import type { MarkState } from "../../../lib/trace";
import s from "./reviews.module.css";


const PILOT_COMMANDS = `python -m arena review-pilot path/to/prs.json \\
  --baseline http:http://127.0.0.1:8081/review \\
  --candidate http:http://127.0.0.1:8082/review \\
  --trials 3 --allow-reviewer-execution \\
  --output-dir runs/my-pr-comparison
ARENA_REVIEW_PILOT_DIR=runs/my-pr-comparison arena serve`;
export const metadata = { title: "PR reviews" };
export const dynamic = "force-dynamic";

/** Pull requests listed before "Show all". */
const PRS_SHOWN = 12;
/** Findings listed for one review before "Show all". */
const FINDINGS_SHOWN = 4;

const DESCRIPTION = "Findings from two reviewers on the same pull requests.";

const percent = (value: number | null) => (value === null ? "n/a" : `${(value * 100).toFixed(1)}%`);
const plural = (count: number, word: string) => `${count} ${word}${count === 1 ? "" : "s"}`;
const reviewerLabel = (side: ReviewSide) => side.reviewer.model || side.reviewer.name;

const statusLabel = (row: ReviewRow) => (row.status === "collected" ? plural(row.findings.length, "finding") : row.status === "invalid" ? "Invalid" : "Unavailable");
// Filled: a review was captured. Hollow: the reviewer output was invalid. Dash: no review.
const statusMark = (row: ReviewRow): MarkState => (row.status === "collected" ? "pass" : row.status === "invalid" ? "fail" : "none");

const reasonLabel = (reason: string) =>
  ({
    baseline_historical_replay_not_fresh_measurement: "Baseline uses archived reviews.",
    candidate_historical_replay_not_fresh_measurement: "Candidate uses archived reviews.",
    incomplete_quality_evidence: "Review coverage, labels or judgments are incomplete.",
    no_verified_clean_negatives: "There is no verified clean PR set.",
  })[reason] ?? reason.replaceAll("_", " ");

// Filled: judged a real issue. Hollow: judged a false positive. Dash: a duplicate.
// Dashed outline: uncertain or not assessed.
const VERDICT_MARK: Record<string, MarkState> = {
  known_issue: "pass",
  novel_issue: "pass",
  false_positive: "fail",
  duplicate: "none",
  uncertain: "unknown",
};

type Finding = ReviewRow["findings"][number];

function FindingItem({ finding, judgment }: { finding: Finding; judgment?: ReviewRow["decisions"][number] }) {
  return (
    <li>
      <p className={s.verdict}>
        <Mark state={judgment ? (VERDICT_MARK[judgment.verdict] ?? "unknown") : "unknown"} />
        {judgment ? judgment.verdict.replaceAll("_", " ") : "Not assessed"}
      </p>
      <p className={s.findingText}>{finding.summary || finding.title}</p>
      <p className={s.where}>
        {finding.file}:{finding.line_start}–{finding.line_end} · {finding.severity}
      </p>
      {finding.evidence && finding.evidence !== finding.summary ? (
        <details className={s.more}>
          <summary>Reviewer evidence</summary>
          <p>{finding.evidence}</p>
        </details>
      ) : null}
      {judgment ? (
        <details className={s.more}>
          <summary>Assessment evidence</summary>
          <p>{judgment.rationale}</p>
          <p>{judgment.evidence}</p>
        </details>
      ) : null}
    </li>
  );
}

function Findings({ name, row }: { name: string; row: ReviewRow }) {
  const item = (finding: Finding, index: number) => (
    <FindingItem finding={finding} judgment={row.decisions.find((decision) => decision.finding_index === index)} key={index} />
  );
  return (
    <section className={s.side}>
      <header className={s.sideHead}>
        <h3>{name}</h3>
        <p>
          <Mark state={statusMark(row)} />
          {statusLabel(row)}
        </p>
      </header>
      {row.reason ? <p className={s.reason}>{row.reason}</p> : null}
      {!row.findings.length ? (
        <p className={s.none}>{row.status === "collected" ? "No findings in this review." : "No review captured."}</p>
      ) : (
        <>
          <ol className={s.findings}>{row.findings.slice(0, FINDINGS_SHOWN).map(item)}</ol>
          {row.findings.length > FINDINGS_SHOWN ? (
            <details className={s.rest}>
              <summary>Show all {row.findings.length} findings</summary>
              <ol className={s.findings} start={FINDINGS_SHOWN + 1}>
                {row.findings.slice(FINDINGS_SHOWN).map((finding, index) => item(finding, index + FINDINGS_SHOWN))}
              </ol>
            </details>
          ) : null}
        </>
      )}
    </section>
  );
}

function PullRequest({ row }: { row: ReviewTrial["results"][number] }) {
  const validRepository = /^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/.test(row.source.repository);
  return (
    <details className={s.pr}>
      <summary>
        <span className={s.prName}>
          {row.source.repository} #{row.source.pull_request}
        </span>
        <span className={s.status}>
          <Mark state={statusMark(row.baseline)} />
          <span className={s.statusRole}>Baseline </span>
          {statusLabel(row.baseline)}
        </span>
        <span className={s.status}>
          <Mark state={statusMark(row.candidate)} />
          <span className={s.statusRole}>Candidate </span>
          {statusLabel(row.candidate)}
        </span>
      </summary>
      <div className={s.prBody}>
        {validRepository ? (
          <p className={s.origin}>
            <a href={`https://github.com/${row.source.repository}/pull/${row.source.pull_request}`} rel="noopener noreferrer" target="_blank">
              Original pull request ↗
            </a>
          </p>
        ) : null}
        <div className={s.sides}>
          <Findings name="Baseline" row={row.baseline} />
          <Findings name="Candidate" row={row.candidate} />
        </div>
        <details className={s.more}>
          <summary>Source revisions</summary>
          <dl className={s.revisions}>
            <div>
              <dt>Base</dt>
              <dd>{row.source.base_revision}</dd>
            </div>
            <div>
              <dt>Head</dt>
              <dd>{row.source.head_revision}</dd>
            </div>
          </dl>
        </details>
      </div>
    </details>
  );
}

/** A rate as a bar and its figure; a dash when the trial could not measure it. */
function Rate({ value }: { value: number | null }) {
  return (
    <span className={s.rate}>
      {value === null ? (
        <Mark state="none" />
      ) : (
        <span aria-hidden="true" className={s.bar}>
          <i style={{ width: `${Math.max(0, Math.min(1, value)) * 100}%` }} />
        </span>
      )}
      {percent(value)}
    </span>
  );
}

export default async function ReviewComparisonPage({ searchParams }: { searchParams: Promise<{ trial?: string }> }) {
  const loaded = await fetchReviewPilot();
  if (loaded.status !== "ready") {
    const title = loaded.status === "empty" ? "No pull-request pilot is loaded" : loaded.status === "invalid" ? "Pilot evidence could not be verified" : "Arena API unavailable";
    return (
      <>
        <PageHeader description={DESCRIPTION} eyebrow="Evaluate" title="PR reviews" />
        <ComparisonNavigation section="reviews" />
        <section aria-labelledby="pilot-state" className={`${s.root} ${s.empty}`}>
          <h2 id="pilot-state">{title}</h2>
          {loaded.status === "empty" ? (
            <>
              <p>
                A pilot runs two reviewers on the same pull requests and scores their findings. The API shows one
                pilot at a time, read from the folder named in ARENA_REVIEW_PILOT_DIR. None is set.
              </p>
              <CodeBlock compact label="Collect a pilot, then serve it">{PILOT_COMMANDS}</CodeBlock>
              <Link href="/compare/reviews">Check again</Link>
            </>
          ) : (
            <>
              <p>No scores are shown. Check the pilot folder and that the API is running, then retry.</p>
              <Link href="/compare/reviews">Retry</Link>
            </>
          )}
        </section>
      </>
    );
  }
  const { report } = loaded;
  const params = await searchParams;
  const requested = Number(params.trial ?? 1);
  const number = Number.isInteger(requested) && requested >= 1 && requested <= report.trial_count ? requested : 1;
  const trial = report.comparisons[number - 1];
  const allSides = report.comparisons.flatMap((comparison) => [comparison.baseline, comparison.candidate]);
  const total = (key: "collected_examples" | "unavailable_examples" | "invalid_reviewer_outputs" | "predicted_finding_total") =>
    allSides.reduce((sum, side) => sum + side.aggregate[key], 0);
  const sides: Array<[string, ReviewSide]> = [
    ["Baseline", trial.baseline],
    ["Candidate", trial.candidate],
  ];
  const scores: Array<[string, number | null, number | null]> = [
    ["Precision", trial.baseline.aggregate.issue_precision, trial.candidate.aggregate.issue_precision],
    ["Recall", trial.baseline.aggregate.issue_recall, trial.candidate.aggregate.issue_recall],
    ["Clean PR false alarms", trial.baseline.aggregate.clean_negative_false_alarm_rate, trial.candidate.aggregate.clean_negative_false_alarm_rate],
  ];
  const sections = [
    { id: "reviewers", label: "Reviewers" },
    { id: "scores", label: "Scores" },
    { id: "pull-requests", label: "Pull requests" },
    { id: "evidence", label: "Evidence" },
  ];
  return (
    <>
      <PageHeader
        actions={
          <p className={`${s.root} ${s.source}`}>
            <span>Source</span>
            {pilotSourceLabel(report)}
          </p>
        }
        description={DESCRIPTION}
        eyebrow="Evaluate"
        title="PR reviews"
      />
      <ComparisonNavigation section="reviews" />
      <div className={s.root}>
        <dl aria-label="All planned reviews" className={s.counts}>
          <div>
            <dt>PRs</dt>
            <dd>{report.unique_pr_count}</dd>
          </div>
          <div>
            <dt>Planned reviews</dt>
            <dd>{report.planned_calls}</dd>
          </div>
          <div>
            <dt>Captured</dt>
            <dd>{total("collected_examples")}</dd>
          </div>
          <div>
            <dt>Unavailable</dt>
            <dd>{total("unavailable_examples")}</dd>
          </div>
          <div>
            <dt>Invalid</dt>
            <dd>{total("invalid_reviewer_outputs")}</dd>
          </div>
          <div>
            <dt>Findings</dt>
            <dd>{total("predicted_finding_total")}</dd>
          </div>
        </dl>

        <div className={s.reading}>
          <aside className={s.aside}>
            <SectionIndex items={sections} />
          </aside>
          <div className={s.sections}>
            {report.trial_count > 1 ? (
              <nav aria-label="Trial" className={s.trials}>
                {report.comparisons.map((_, index) => (
                  <Link aria-current={number === index + 1 ? "page" : undefined} href={`/compare/reviews?trial=${index + 1}`} key={index}>
                    Trial {index + 1}
                  </Link>
                ))}
              </nav>
            ) : null}

            <section aria-labelledby="reviewers-title" className={s.section} id="reviewers">
              <h2 id="reviewers-title">Reviewers</h2>
              <ul className={s.identities}>
                {sides.map(([role, side]) => (
                  <li key={role}>
                    <span className={s.role}>{role}</span>
                    <strong>{reviewerLabel(side)}</strong>
                    <span className={s.kind}>{reviewSourceLabel(side)}</span>
                  </li>
                ))}
              </ul>
            </section>

            <section aria-labelledby="scores-title" className={s.section} id="scores">
              <h2 id="scores-title">Scores</h2>
              {trial.directional_eligible ? (
                <table className={s.scores}>
                  <caption>Trial {number} scores</caption>
                  <thead>
                    <tr>
                      <th scope="col">Metric</th>
                      <th scope="col">Baseline</th>
                      <th scope="col">Candidate</th>
                    </tr>
                  </thead>
                  <tbody>
                    {scores.map(([metric, baseline, candidate]) => (
                      <tr key={metric}>
                        <th scope="row">{metric}</th>
                        <td>
                          <Rate value={baseline} />
                        </td>
                        <td>
                          <Rate value={candidate} />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              ) : (
                <>
                  <p className={s.statement}>No comparable scores for this trial</p>
                  <ul className={s.reasons}>
                    {trial.reasons.map((reason) => (
                      <li key={reason}>
                        <Mark state="fail" />
                        {reasonLabel(reason)}
                      </li>
                    ))}
                  </ul>
                </>
              )}
            </section>

            <section aria-labelledby="prs-title" className={s.section} id="pull-requests">
              <h2 id="prs-title">Pull requests</h2>
              <div aria-label="Every planned pull request" className={s.results} role="group">
                <div className={s.columns}>
                  <span>Pull request · Trial {number}</span>
                  <span>Baseline</span>
                  <span>Candidate</span>
                </div>
                {trial.results.slice(0, PRS_SHOWN).map((row) => (
                  <PullRequest key={row.id} row={row} />
                ))}
                {trial.results.length > PRS_SHOWN ? (
                  <details className={s.rest}>
                    <summary>Show all {trial.results.length} pull requests</summary>
                    {trial.results.slice(PRS_SHOWN).map((row) => (
                      <PullRequest key={row.id} row={row} />
                    ))}
                  </details>
                ) : null}
              </div>
            </section>

            <section aria-labelledby="evidence-title" className={s.section} id="evidence">
              <h2 id="evidence-title">Evidence</h2>
              <dl className={s.facts}>
                <div>
                  <dt>Frozen plan</dt>
                  <dd>
                    <Hash value={report.plan_sha256} />
                  </dd>
                </div>
                <div>
                  <dt>Trials</dt>
                  <dd>{report.trial_count}</dd>
                </div>
              </dl>
              <p className={s.note}>
                {plural(report.trial_count, "trial")}. Repeated reviews are not additional independent PRs. Repair tests are separate.
              </p>
            </section>
          </div>
        </div>
      </div>
    </>
  );
}
