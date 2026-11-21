import { EmptyState } from "../../components/EmptyState";
import { PageHeader } from "../../components/PageHeader";
import { RunExplorer } from "../../components/RunExplorer";
import { fetchJson, RunSummary } from "../../lib/api";


export const metadata = { title: "Runs" };

/** The most the API returns in one list. */
const RUN_LIMIT = 500;

export default async function Runs() {
  const runs = await fetchJson<RunSummary[]>(`/runs?include_attestation=true&limit=${RUN_LIMIT}`);
  return (
    <>
      <PageHeader
        eyebrow="Results"
        title="Runs"
        description={
          runs.length >= RUN_LIMIT
            ? `The ${RUN_LIMIT} most recent saved runs, with repaired rate and trust status. Older runs open by their address.`
            : "Every saved run, newest first, with its repaired rate and trust status."
        }
      />
      {runs.length === 0 ? (
        <EmptyState
          title="No runs to show"
          message="The API has no saved runs. Record one with the command below, then reload."
          command={
            "arena run benchmark_sets/audit_v1 --reviewer reference-patch --mode full --allow-local-execution"
          }
        />
      ) : (
        <RunExplorer runs={runs} />
      )}
    </>
  );
}
