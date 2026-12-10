import { EmptyState } from "../../components/EmptyState";
import { LeaderboardTable } from "../../components/LeaderboardTable";
import { PageHeader } from "../../components/PageHeader";
import { fetchJson, LeaderboardRow, type RunDetail } from "../../lib/api";
import { traceFromCase, type CaseTrace } from "../../lib/trace";


export const metadata = { title: "Leaderboard" };
const emptyCommand = `arena run benchmark_sets/audit_v1 --reviewer reference-patch --mode full --allow-local-execution
arena serve`;

/** Rows that get a per-case record; the rest fall back to the rates the run reported. */
const DETAIL_CAP = 40;
const DETAIL_BATCH = 6;

export default async function LeaderboardPage() {
  // include_unverified mirrors `arena leaderboard --include-unverified`: local runs
  // are trusted-local and would otherwise be filtered out server-side, leaving the
  // page empty. Rows carry their own `verified` flag so the table can mark which
  // ones fall short of the comparable-by-default policy.
  const rows = await fetchJson<LeaderboardRow[]>(
    "/leaderboard?include_unverified=true&include_attestation=true&limit=200",
  );
  // The leaderboard endpoint is aggregate only. The per-case record behind each row
  // comes from the run itself, so the figure can show how far every case got.
  // Rows are taken in the order the page opens with (repaired rate, highest first),
  // capped, and fetched a few at a time so one view never fires dozens of requests at once.
  const byDefaultOrder = [...rows].sort(
    (a, b) => (b.deterministic_metrics?.validated_case_rate ?? -1) - (a.deterministic_metrics?.validated_case_rate ?? -1),
  );
  const ids = [...new Set(byDefaultOrder.filter((row) => row.detail_available !== false).map((row) => row.run_id))].slice(0, DETAIL_CAP);
  const details: (RunDetail | null)[] = [];
  for (let start = 0; start < ids.length; start += DETAIL_BATCH) {
    const batch = ids.slice(start, start + DETAIL_BATCH);
    details.push(...(await Promise.all(batch.map((id) => fetchJson<RunDetail>(`/runs/${id}`).catch(() => null)))));
  }
  const traces: Record<string, CaseTrace[]> = {};
  details.forEach((detail, index) => {
    const cases = (detail as { case_results?: Parameters<typeof traceFromCase>[0][] } | null)?.case_results;
    if (cases?.length) traces[ids[index]] = cases.map(traceFromCase);
  });

  return (
    <>
      <PageHeader
        eyebrow="Results"
        title="Leaderboard"
        description="Runs recorded by your local API, ranked by repaired cases. Each row shows how far every case got."
      />
      {rows.length ? (
        <LeaderboardTable rows={rows} traces={traces} />
      ) : (
        // Deliberately NOT falling back to the committed audit snapshot: showing
        // shipped results here would read as the viewer's own measurements. The
        // published audit numbers have their own route, clearly labelled.
        <EmptyState
          title="No runs recorded yet"
          message="Your local API has no runs yet. Record one with the commands below, then reload. The published audit results are at /reports/audit-v1."
          command={emptyCommand}
        />
      )}
    </>
  );
}
