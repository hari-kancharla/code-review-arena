import { DocsLayout } from "../../../components/DocsLayout";
import { PageHeader } from "../../../components/PageHeader";


export const metadata = { title: "Metrics" };

const metrics = [
  ["detection_precision", "Localized seeded detections divided by localized detections plus unmatched findings."],
  ["detection_recall", "Seeded cases correctly detected and localized divided by all cases."],
  ["detection_f_beta", "Weighted harmonic mean of detection precision and recall. It says nothing about whether the repair works."],
  ["validated_case_rate", "The main metric in full mode. Cases where the patch applied, passed the tests and satisfied the validators, divided by eligible cases (those with runnable tests)."],
  ["complete_repair_rate", "Repair-success dimension: cases where every seeded bug was repaired."],
  ["bug_completeness_rate", "Review-accuracy dimension: cases where every seeded bug was detected."],
  ["supported_claim_rate", "Trustworthiness dimension: findings that matched a real bug divided by judged findings."],
  ["validated_f_beta", "Deprecated. It combined case-level passes with finding-level false positives. Use validated_case_rate instead."],
  ["deterministic_pass_rate", "Fraction of cases with a complete deterministic pass (equal to validated_case_rate)."],
  ["patch_apply_rate", "Cleanly applied patches divided by provided patches."],
  ["structural_pass_rate", "Passed validators divided by validators run."],
  ["test_pass_rate", "Passed required test executions divided by tests run."],
  ["false_positives_per_case", "Unmatched findings divided by case count."],
  ["cost_per_validated_fix", "Estimated total reviewer cost divided by deterministic passes."],
];

export default function MetricsPage() {
  return (
    <>
      <PageHeader eyebrow="Docs" title="Metrics" description="What each metric measures. Detection and validation are reported separately." />
      <DocsLayout>
        <div className="definition-callout">
          <p><code>detection_f_beta</code> = found and localized the seeded bug.</p>
          <p><code>validated_case_rate</code> = found and localized the bug, and the patch applied, passed the tests and satisfied the validators.</p>
        </div>
        <dl className="metric-definitions">
          {metrics.map(([name, definition]) => (
            <div key={name}><dt><code>{name}</code></dt><dd>{definition}</dd></div>
          ))}
        </dl>
        <p>Beta sets the balance between precision and recall. <code>0.5</code> favors precision, <code>1.0</code> weighs them equally and <code>2.0</code> favors recall.</p>
      </DocsLayout>
    </>
  );
}
