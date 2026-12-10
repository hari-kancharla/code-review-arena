import type { RunComparison } from "../../lib/api";
import s from "./compare.module.css";

type Unit = "rate" | "number" | "ms" | "cost";
type MetricValues = RunComparison["summary"]["metric_comparison"][string];

const METRICS: Array<{ metric: string; label: string; unit: Unit; direction: "higher" | "lower" }> = [
  { metric: "validated_case_rate", label: "Validated case rate", unit: "rate", direction: "higher" },
  { metric: "detection_f_beta", label: "Detection F-beta", unit: "rate", direction: "higher" },
  { metric: "test_pass_rate", label: "Test pass rate", unit: "rate", direction: "higher" },
  { metric: "patch_apply_rate", label: "Patch apply rate", unit: "rate", direction: "higher" },
  { metric: "false_positives_per_case", label: "False positives / case", unit: "number", direction: "lower" },
  { metric: "latency_per_case_ms", label: "Latency / case", unit: "ms", direction: "lower" },
  { metric: "cost_per_validated_fix", label: "Cost / validated fix", unit: "cost", direction: "lower" },
];

/**
 * The run-level metrics as one table. They are directional statistics, so they are
 * printed only when the trust policy allows a direction; otherwise the page says
 * once that they are suppressed.
 */
export function MetricTable({ comparison }: { comparison: RunComparison }) {
  if (!comparison.directional_eligible) {
    return (
      <dl className={s.suppressed}>
        <div>
          <dt>{METRICS.map((item) => item.label).join(" · ")}</dt>
          <dd>not compared: this pair is inspect only</dd>
        </div>
        <div>
          <dt>Paired validation movement</dt>
          <dd>{pairedTestNote(comparison)}</dd>
        </div>
      </dl>
    );
  }
  return (
    <div aria-label="Comparison metrics" className={s.scroll} role="region" tabIndex={0}>
      <table className={`${s.table} ${s.metrics}`}>
        <caption className="ui-visually-hidden">Run-level metrics for the baseline and the candidate</caption>
        <thead>
          <tr>
            <th scope="col">Metric</th>
            <th scope="col">Baseline</th>
            <th scope="col">Candidate</th>
            <th scope="col">Difference</th>
          </tr>
        </thead>
        <tbody>
          {METRICS.map((item) => (
            <MetricRow key={item.metric} values={comparison.summary.metric_comparison[item.metric]} {...item} />
          ))}
          <tr>
            <th scope="row">
              Paired validation movement
              <span className={s.sub}>{pairedTestNote(comparison)}</span>
            </th>
            <td />
            <td />
            <td>
              +{comparison.summary.improved} / −{comparison.summary.regressed}
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  );
}

function MetricRow({
  values,
  label,
  unit,
  direction,
}: {
  values: MetricValues | undefined;
  label: string;
  unit: Unit;
  direction: "higher" | "lower";
}) {
  const baseline = values ? formatMetric(values.baseline, unit) : "?";
  const candidate = values ? formatMetric(values.candidate, unit) : "?";
  const measured = values != null && values.delta !== null && baseline !== "?" && candidate !== "?";
  return (
    <tr>
      <th scope="row">
        {label}
        <span className={s.sub}>
          {direction} is better · {values?.denominator_label ?? "denominator unavailable"}
        </span>
      </th>
      {measured ? (
        <>
          <td>
            {baseline}
            <SideNote
              ci={confidenceInterval(values.baseline_ci_low, values.baseline_ci_high, unit)}
              denominator={values.baseline_denominator}
              support={values.baseline_support_counts}
            />
          </td>
          <td>
            {candidate}
            <SideNote
              ci={confidenceInterval(values.candidate_ci_low, values.candidate_ci_high, unit)}
              denominator={values.candidate_denominator}
              support={values.candidate_support_counts}
            />
          </td>
          <td>{formatDelta(values.delta as number, unit)}</td>
        </>
      ) : (
        <td className={s.unmeasured} colSpan={3}>
          Not measured
          <span className={s.sub}>one or both values are unavailable</span>
        </td>
      )}
    </tr>
  );
}

function SideNote({
  ci,
  denominator,
  support,
}: {
  ci: string | null;
  denominator: number | null;
  support: MetricValues["baseline_support_counts"];
}) {
  return (
    <>
      <span className={s.sub}>
        {ci ? `${ci} · ` : ""}n {denominator ?? "?"}
      </span>
      {support ? (
        <span className={s.sub}>
          TP/FP/FN {support.true_positive}/{support.false_positive}/{support.false_negative}
        </span>
      ) : null}
    </>
  );
}

function formatMetric(value: number | null, unit: Unit) {
  if (value === null) return "?";
  if (unit === "rate") return `${(value * 100).toFixed(1)}%`;
  if (unit === "cost") return `$${value.toFixed(4)}`;
  if (unit === "ms") return `${value.toFixed(1)} ms`;
  return value.toFixed(2);
}

function formatDelta(value: number, unit: Unit) {
  const sign = value > 0 ? "+" : "";
  if (unit === "rate") return `${sign}${(value * 100).toFixed(1)} pp`;
  if (unit === "cost") return `${sign}$${value.toFixed(4)}`;
  if (unit === "ms") return `${sign}${value.toFixed(1)} ms`;
  return `${sign}${value.toFixed(2)}`;
}

function confidenceInterval(low: number | null, high: number | null, unit: Unit) {
  if (low === null || high === null) return null;
  return `CI ${formatMetric(low, unit)}–${formatMetric(high, unit)}`;
}

function pairedTestNote(comparison: RunComparison) {
  if (!comparison.directional_eligible) return "not tested: this pair is inspect only";
  const pValue = comparison.summary.paired_validation_p_value;
  return `exact McNemar p=${pValue === null ? "?" : pValue.toFixed(3)} · ${comparison.summary.discordant_case_count} discordant`;
}
