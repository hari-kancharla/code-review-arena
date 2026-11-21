import { CodeBlock } from "../../../components/CodeBlock";
import { DocsLayout } from "../../../components/DocsLayout";
import { PageHeader } from "../../../components/PageHeader";


export const metadata = { title: "Troubleshooting" };

const install = `python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"`;

export default function TroubleshootingPage() {
  return (
    <>
      <PageHeader eyebrow="Docs" title="Troubleshooting" description="Fixes for common problems with installation, reports, the API and the dashboard." />
      <DocsLayout>
        <h2><code>arena</code> command not found or <code>pytest</code> not found</h2>
        <p>Create a virtual environment, activate it and install Arena in editable mode:</p>
        <CodeBlock compact>{install}</CodeBlock>
        <h2>Virtual environment not activated</h2>
        <p>Run <code>source .venv/bin/activate</code>, then check that <code>which arena</code> finds the command.</p>
        <h2>npm dependencies missing</h2>
        <CodeBlock compact>{`cd dashboard
npm install
npm run build`}</CodeBlock>
        <h2>Stale Docker containers</h2>
        <p>Stop the running services with <code>docker compose down</code>, then rebuild and start them with <code>docker compose up --build</code>.</p>
        <h2>API healthy but dashboard stale</h2>
        <p>Restart the Next.js development server. The report and verification pages read generated JSON, so regenerate it after new runs.</p>
        <h2>Audit report missing</h2>
        <CodeBlock compact>{`arena run benchmark_sets/audit_v1 --reviewer reference-patch --mode full --allow-local-execution
arena audit-report runs/ --output docs/reports/audit-v1-results.md`}</CodeBlock>
        <h2>No runs shown</h2>
        <p>Pages that use the API show only runs saved in the configured database. Generate a run, start <code>arena serve</code> and reload the page. The report and verification pages read generated JSON instead.</p>
      </DocsLayout>
    </>
  );
}
