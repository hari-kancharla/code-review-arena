import { DocsLayout } from "../../../components/DocsLayout";
import { PageHeader } from "../../../components/PageHeader";


export const metadata = { title: "Patch validation" };

const pipeline = ["reviewer JSON", "suggested_patch", "temporary workspace", "git apply", "tests", "validators", "deterministic outcome"];

export default function PatchValidationPage() {
  return (
    <>
      <PageHeader eyebrow="Docs" title="Patch validation" description="What Arena does with a reviewer's patch, from the JSON response to the result." />
      <DocsLayout>
        <ol aria-label="Patch validation steps" className="docs-steps">
          {pipeline.map((stage, index) => (
            <li key={stage}>
              <span>{String(index + 1).padStart(2, "0")}</span>
              {stage}
            </li>
          ))}
        </ol>
        <h2>Workspace isolation</h2>
        <p>The buggy <code>after/</code> snapshot is copied beneath the run workspace. Patches and tests execute against that copy; benchmark fixtures are never edited.</p>
        <h2>Applying a patch</h2>
        <p>A finding may include a unified diff as <code>suggested_patch</code>. Arena applies it with <code>git apply</code>; missing or non-clean patches cannot pass required validation.</p>
        <h2>Execution</h2>
        <p>When configured, regression tests run after a clean patch application and validator checks inspect repair properties. Local execution remains explicit opt-in.</p>
      </DocsLayout>
    </>
  );
}
