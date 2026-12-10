import { CodeBlock } from "../../../components/CodeBlock";
import { DocsLayout } from "../../../components/DocsLayout";
import { PageHeader } from "../../../components/PageHeader";


export const metadata = { title: "Getting started" };

const commands = `python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"
arena validate benchmark_sets/audit_v1
arena run benchmark_sets/audit_v1 \\
  --case-id security_fastapi_multitenant_admin_bypass_001 \\
  --reviewer reference-patch --mode full --allow-local-execution
arena repeat benchmark_sets/audit_v1 \\
  --reviewer reference-patch --trials 3 --mode full --allow-local-execution
arena serve`;


export default function GettingStartedPage() {
  return (
    <>
      <PageHeader eyebrow="Docs" title="Getting started" description="Run a deterministic benchmark locally without provider credentials." />
      <DocsLayout>
        <p>Start with one case: the gate tells you whether the proposed repair passed, failed, or was not measured. Full-pack reports are calibration evidence, not a frontier-model ranking.</p>
        <CodeBlock compact>{commands}</CodeBlock>
        <h2>Safe execution</h2>
        <p>Local test execution is disabled by default. Pass <code>--allow-local-execution</code> only for benchmark fixtures you trust; configured Docker execution is preferred for stronger isolation. Docker is not needed for installing Arena, unit tests, pack validation, or review-only mode. Operators with an already configured Docker runtime can set <code>ARENA_DOCKER_RUNTIME</code>; Arena records the selection but does not install or certify it.</p>
      </DocsLayout>
    </>
  );
}
