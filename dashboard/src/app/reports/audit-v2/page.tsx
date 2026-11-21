import { AuditReportView } from "../../../components/AuditReportView";
import { CodeBlock } from "../../../components/CodeBlock";
import { PageHeader } from "../../../components/PageHeader";
import { readAuditReport } from "../../../lib/auditReport";


export const metadata = { title: "audit_v2 report" };
const DESCRIPTION =
  "A local execution-backed audit on 10 certified logic-defect cases, contrasting the verified reference patch with a generic adversarial baseline.";

export default function AuditV2ReportPage() {
  const { report, error } = readAuditReport("audit-v2.json");

  if (error) {
    return (
      <>
        <PageHeader eyebrow="Audit report" title="Audit pack v2" description={DESCRIPTION} />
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
        <PageHeader eyebrow="Audit report" title="Audit pack v2" description={DESCRIPTION} />
        <section className="panel empty">
          <h2>No audit report yet</h2>
          <p>Run the pack and write the report file with the commands below, then reload.</p>
          <CodeBlock
            compact
          >{`arena run benchmark_sets/audit_v2 --reviewer reference-patch --mode full --allow-local-execution
arena run benchmark_sets/audit_v2 --reviewer shallow-patch --mode full --allow-local-execution
arena audit-report runs/ --output docs/reports/audit-v2-results.md --json-output dashboard/public/reports/audit-v2.json --benchmark-set audit_v2`}</CodeBlock>
        </section>
      </>
    );
  }

  return (
    <>
      <PageHeader eyebrow="Audit report" title="Audit pack v2" description={DESCRIPTION} />
      <AuditReportView report={report} packId="audit_v2" />
    </>
  );
}
