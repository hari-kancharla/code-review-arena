import Link from "next/link";
import { stamp } from "../lib/dates";

import { CodeBlock } from "./CodeBlock";
import { shortFailureLabel } from "./FailureReasonList";
import { StatusBadge } from "./StatusBadge";
import { AuditReport, AuditReviewerRow } from "../lib/auditReport";
import { percent } from "../lib/stats";
import { CONTROL_BASELINE_NOTE, reviewerDisplayName } from "../lib/reviewers";
import { Mark, ReviewerRows, TraceLegend, type ReviewerRow, type StageSummary } from "./viz/Trace";
import { ViewSwitch } from "./viz/ViewSwitch";

type CaseStudy = AuditReport["case_studies"][number];

/** The body of an audit report (everything below the page header), shared by every pack. */
export function AuditReportView({
  report,
  packId,
}: {
  report: AuditReport;
  packId: string;
}) {
  return (
    <>
      <section className="report-section">
        <h2>Summary</h2>
        <dl className="report-summary">
          <ReportFact term="Cases" value={String(report.summary.case_count)} />
          <ReportFact term="Primary metric" value="validated_case_rate" code />
          <ReportFact
            term="Validation"
            value={
              report.reviewers.some((row) => row.structural_pass_rate != null)
                ? "patch apply + tests + validators"
                : "patch apply + tests"
            }
          />
          <ReportFact term="Source" value="local run artifacts" />
        </dl>
        <p className="section-caption">
          Generated {stamp(report.generated_at)}
        </p>
      </section>

      <section className="report-section">
        <h2>Reviewer comparison</h2>
        <ViewSwitch
          aside={<TraceLegend whisker={false} />}
          figure={<ReviewerRows rows={reviewerRows(report)} />}
          id={`report-${packId}`}
          label="Reviewer comparison"
          table={<ReviewerTable rows={report.reviewers} />}
        />
        <p className="section-caption">
          The report file holds rates only, so each stage shows its rate in tenths on a 0% to 100%
          axis. Repaired is the share of execution-backed cases (those with runnable tests).
          Detected is detection recall. {CONTROL_BASELINE_NOTE}
        </p>
      </section>

      <section className="report-section">
        <h2>Case studies</h2>
        {report.case_studies.length === 0 ? (
          <p className="empty-inline">
            No failing case evidence appears in this generated report.
          </p>
        ) : (
          <>
            <div aria-hidden="true" className="study-head">
              <span>Case</span>
              <span>Reviewer</span>
              <span>Finding at</span>
              <span>Outcome</span>
            </div>
            <ul className="study-lines">
              {report.case_studies.slice(0, STUDY_CAP).map((study) => (
                <CaseStudyLine key={`${study.case_id}-${study.reviewer}-${study.model}`} packId={packId} study={study} />
              ))}
            </ul>
            {report.case_studies.length > STUDY_CAP ? (
              <details className="study-more">
                <summary>Show all {report.case_studies.length} case studies</summary>
                <ul className="study-lines">
                  {report.case_studies.slice(STUDY_CAP).map((study) => (
                    <CaseStudyLine key={`${study.case_id}-${study.reviewer}-${study.model}`} packId={packId} study={study} />
                  ))}
                </ul>
              </details>
            ) : null}
          </>
        )}
      </section>

      <section className="report-section">
        <h2>Reproduce</h2>
        <CodeBlock compact>{report.reproducibility_commands.join("\n")}</CodeBlock>
      </section>

      <section className="report-section">
        <h2>Limitations</h2>
        <ul className="limitations-list">
          {report.limitations.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ul>
      </section>
    </>
  );
}

/** Case studies listed before the rest fold behind "Show all". */
const STUDY_CAP = 6;

/** One case study as one line: which case, which reviewer, where it pointed, where it stopped. */
function CaseStudyLine({ study, packId }: { study: CaseStudy; packId: string }) {
  const location = detectedLocation(study.finding_summary);
  return (
    <li>
      <Link className="study-case" href={`/cases/${study.case_id}?benchmark_set=${packId}`}>
        {study.case_id}
      </Link>
      <span className="study-reviewer">{study.model ? `${study.reviewer}:${study.model}` : study.reviewer}</span>
      <span className="study-file">{location ?? "no location recorded"}</span>
      <span className="study-outcome">
        {study.failure_reasons.length ? (
          study.failure_reasons.map((reason) => (
            <span key={reason}>
              <Mark state="fail" /> {shortFailureLabel(reason).toLowerCase()}
            </span>
          ))
        ) : (
          <span>
            <Mark state="repaired" /> repair passed
          </span>
        )}
      </span>
    </li>
  );
}

/** Best-effort extraction of a file-like path from a reviewer's free-text finding summary. */
function detectedLocation(summary: string): string | null {
  const match = summary.match(/\b[\w-]+(?:\/[\w.-]+)*\.[A-Za-z0-9]{1,8}\b/);
  return match ? match[0] : null;
}

function ReportFact({
  term,
  value,
  code = false,
}: {
  term: string;
  value: string;
  code?: boolean;
}) {
  return (
    <div className="report-fact">
      <dt>{term}</dt>
      <dd>{code ? <code>{value}</code> : value}</dd>
    </div>
  );
}

function ReviewerTable({ rows }: { rows: AuditReviewerRow[] }) {
  return (
    <div aria-label="Table" className="table-scroll" role="region" tabIndex={0}>
      <table className="data-table dense-table">
        <thead>
          <tr>
            <th>Reviewer</th>
            <th>Model</th>
            <th>Trust</th>
            <th>Pack snapshot</th>
            <th>Run</th>
            <th>
              Detection <span className="nowrap">F-beta</span>
            </th>
            <th>
              Validated <span className="nowrap">rate</span>
            </th>
            <th>Deterministic pass rate</th>
            <th>Patch apply rate</th>
            <th>Test pass rate</th>
            <th>Structural pass rate</th>
            <th>False positives / case</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={`${row.run_id}-${row.reviewer}-${row.model}-${row.mode}`}>
              <td>
                <span className="reviewer-name">
                  <strong>{reviewerDisplayName(row)}</strong>
                </span>
              </td>
              <td>{row.model || "-"}</td>
              <td>{auditTrust(row)}</td>
              <td><code>{shortDigest(row.snapshot_manifest_digest ?? row.pack_checksum)}</code></td>
              <td><code>{row.run_id}</code></td>
              <td>{metric(row.detection_f_beta)}</td>
              <td className="strong-metric">{metric(row.validated_case_rate)}</td>
              <td>{rate(row.deterministic_pass_rate)}</td>
              <td>{rate(row.patch_apply_rate)}</td>
              <td>{rate(row.test_pass_rate)}</td>
              <td>{rate(row.structural_pass_rate)}</td>
              <td>{metric(row.false_positives_per_case)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** One figure row per reviewer row of the report, in the report's own order. */
function reviewerRows(report: AuditReport): ReviewerRow[] {
  const withValidators = report.reviewers.some((row) => row.structural_pass_rate != null);
  const tenths = (value: number | null) => (value == null ? null : Math.round(Math.max(0, Math.min(1, value)) * 10));
  const whole = (value: number | null) => (value == null ? null : Math.round(Math.max(0, Math.min(1, value)) * 100));
  const dash = "\u2013";
  const text = (value: number | null) => (value == null ? dash : percent(value));
  // The report file records rates and no counts, so nothing here is printed as k/n.
  return report.reviewers.map((row) => {
    const summary: StageSummary[] = [
      { label: "Detected", filled: tenths(row.detection_recall), total: 10, text: text(row.detection_recall) },
      { label: "Applied", filled: tenths(row.patch_apply_rate), total: 10, text: text(row.patch_apply_rate) },
      { label: "Tests", filled: tenths(row.test_pass_rate), total: 10, text: text(row.test_pass_rate) },
      ...(withValidators
        ? [{ label: "Validators", filled: tenths(row.structural_pass_rate), total: 10, text: text(row.structural_pass_rate) }]
        : []),
      { label: "Repaired", filled: tenths(row.validated_case_rate), total: 10, text: text(row.validated_case_rate), repaired: true },
    ];
    return {
      id: `${row.run_id}-${row.reviewer}-${row.model}-${row.mode}`,
      name: row.model ? `${row.reviewer}:${row.model}` : row.reviewer,
      meta: `${row.mode} \u00b7 run ${row.run_id}`,
      trust: row.comparability?.eligible
        ? { state: "pass", text: "policy eligible" }
        : { state: row.comparability ? "fail" : "unknown", text: row.comparability ? "inspect only" : "trust not recorded" },
      summary,
      percent: true,
      repaired: whole(row.validated_case_rate),
      detected: whole(row.detection_recall),
      total: 100,
      result: row.validated_case_rate == null ? "not measured" : `${percent(row.validated_case_rate)} repaired`,
      note: row.primary_failure_mode ? `Stops at: ${shortFailureLabel(row.primary_failure_mode).toLowerCase()}` : undefined,
    };
  });
}

function rate(value: number | null) {
  return value == null ? "-" : `${(value * 100).toFixed(1)}%`;
}

function metric(value: number | null) {
  return value == null ? "-" : value.toFixed(3);
}

function auditTrust(row: AuditReviewerRow) {
  if (row.comparability?.eligible) return <StatusBadge tone="success">Policy eligible</StatusBadge>;
  return (
    <StatusBadge tone="warning">
      {row.comparability ? "Inspect only" : "Trust not recorded"}
    </StatusBadge>
  );
}

function shortDigest(value: string | null | undefined) {
  return value ? `${value.slice(0, 10)}…` : "not recorded";
}
