import { AuditReportView } from "../../../components/AuditReportView";
import { CodeBlock } from "../../../components/CodeBlock";
import { PageHeader } from "../../../components/PageHeader";
import { readAuditReport } from "../../../lib/auditReport";


export const metadata = { title: "audit_v1 report" };
const DESCRIPTION =
  "A local execution-backed audit of code-review agents on 10 patch-required seeded bugs.";

export default function AuditV1ReportPage() {
  const { report, error } = readAuditReport("audit-v1.json");

  if (error) {
    return (
      <>
        <PageHeader eyebrow="Audit report" title="Audit pack v1" description={DESCRIPTION} />
        <section className="panel empty">
          <h2>Report data could not be read</h2>
          <p>{error}</p>
        </section>
      </>
    );
  }

  if (!report || report.empty) {
    return (
      <>
        <PageHeader eyebrow="Audit report" title="Audit pack v1" description={DESCRIPTION} />
        <section className="panel empty">
          <h2>No audit report yet</h2>
          <p>Run the pack and write the report file with the commands below, then reload.</p>
          <CodeBlock
            compact
          >{`arena run benchmark_sets/audit_v1 --reviewer reference-patch --mode full --allow-local-execution
arena audit-report runs/ --output docs/reports/audit-v1-results.md --json-output dashboard/public/reports/audit-v1.json`}</CodeBlock>
        </section>
      </>
    );
  }

  return (
    <>
      <PageHeader eyebrow="Audit report" title="Audit pack v1" description={DESCRIPTION} />
      <AuditReportView report={report} packId="audit_v1" />
    </>
  );
}
