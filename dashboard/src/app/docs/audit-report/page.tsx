import { DocsLayout } from "../../../components/DocsLayout";
import { PageHeader } from "../../../components/PageHeader";


export const metadata = { title: "Audit report" };

export default function AuditReportDocsPage() {
  return (
    <>
      <PageHeader
        eyebrow="Docs"
        title="Audit report"
        description="Aggregate audit_v1 runs into Markdown and dashboard JSON."
      />
      <DocsLayout>
        <pre className="code-block">arena audit-report runs/ --output docs/reports/audit-v1-results.md</pre>
        <p>
          The command reads real <code>runs/*/run.json</code> files for benchmark set{" "}
          <code>audit_v1</code> only. It also writes{" "}
          <code>dashboard/public/reports/audit-v1.json</code> for the{" "}
          <a href="/reports/audit-v1">/reports/audit-v1</a> page.
        </p>
        <h2>Data integrity</h2>
        <p>
          Report tables contain only saved run outputs. Reference and mock reviewers are
          labeled as deterministic controls; real model rows appear only when a recorded
          run exists.
        </p>
      </DocsLayout>
    </>
  );
}
