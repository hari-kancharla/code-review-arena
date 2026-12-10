import { CaseCatalog } from "../../components/CaseCatalog";
import { EmptyState } from "../../components/EmptyState";
import { PageHeader } from "../../components/PageHeader";
import { CaseSummary, fetchJson } from "../../lib/api";


export const metadata = { title: "Cases" };
export default async function Cases() {
  // Every shipped pack. A pack missing from this list is invisible in the
  // catalogue even though it validates, certifies and runs in CI, so
  // tests/test_published_facts.py asserts this list against benchmark_sets/.
  const [v1, auditV1, auditV2] = await Promise.all([
    fetchJson<CaseSummary[]>("/cases?benchmark_set=v1"),
    fetchJson<CaseSummary[]>("/cases?benchmark_set=audit_v1"),
    fetchJson<CaseSummary[]>("/cases?benchmark_set=audit_v2"),
  ]);
  // The catalog lists packs in this order.
  const cases = [...auditV2, ...auditV1, ...v1];
  return (
    <>
      <PageHeader
        eyebrow="Results"
        title="Benchmark cases"
        description="Every seeded pull-request bug in the shipped packs, with its category, severity, stack and what a repair has to pass."
      />
      {cases.length === 0 ? (
        <EmptyState
          title="No cases to show"
          message="The API returned no cases. Restart it with arena serve, then reload this page."
          command={"arena serve"}
        />
      ) : (
        <CaseCatalog cases={cases} />
      )}
    </>
  );
}
