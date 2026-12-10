import { Suspense } from "react";
import { ComparisonNavigation } from "../../components/ComparisonNavigation";
import { ComparisonWorkbench } from "../../components/ComparisonWorkbench";
import { PageHeader } from "../../components/PageHeader";
import { fetchJson, RunSummary } from "../../lib/api";


export const metadata = { title: "Compare runs" };
export default async function ComparePage() {
  const runs = await fetchJson<RunSummary[]>("/runs");
  return (
    <>
      <PageHeader
        eyebrow="Evaluate"
        title="Compare runs"
        description="Pick two runs of the same pack revision. Each case is shown stage by stage for both runs, with the differences marked."
        actions={<a className="button" href="/docs/metrics">Metric definitions</a>}
      />
      <ComparisonNavigation section="repairs" />
      <Suspense fallback={<p className="section-caption" role="status">Loading comparison…</p>}>
        <ComparisonWorkbench runs={runs} />
      </Suspense>
    </>
  );
}
