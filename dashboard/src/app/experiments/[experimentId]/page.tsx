import Link from "next/link";

import { PageHeader } from "../../../components/PageHeader";
import { Capped } from "../../../components/forms/Capped";
import f from "../../../components/forms/forms.module.css";
import { Mark } from "../../../components/viz/Trace";
import type { AggregateMetric, ExperimentDetail } from "../../../lib/api";
import { fetchRecord } from "../../../lib/apiPage";
import { stamp, safeDecode } from "../../../lib/dates";
import s from "../experiments.module.css";

/** Variants listed before "Show all". */
const VARIANT_CAP = 6;
/** Attached runs listed before "Show all". */
const RUN_CAP = 12;

const count = (n: number, noun: string) => `${n} ${noun}${n === 1 ? "" : "s"}`;

export async function generateMetadata({ params }: { params: Promise<{ experimentId: string }> }) {
  const { experimentId } = await params;
  return { title: `Experiment ${safeDecode(experimentId)}` };
}

export default async function ExperimentDetailPage({
  params,
}: {
  params: Promise<{ experimentId: string }>;
}) {
  const { experimentId } = await params;
  const experiment = await fetchRecord<ExperimentDetail>(`/experiments/${experimentId}`);
  const compatible = experiment.runs.filter((run) => run.protocol_eligible).length;
  const eligible = experiment.runs.filter((run) => run.trust_eligible).length;
  const attested = experiment.runs.filter((run) => run.attestation_ok === true).length;
  return (
    <div className={`${f.root} ${s.page}`}>
      <PageHeader
        eyebrow={experiment.benchmark_set}
        title={experiment.name}
        description={experiment.description || "Repeated-trial benchmark experiment."}
        actions={
          <Link className={`${f.link} ${f.tap}`} href="/experiments">
            All experiments
          </Link>
        }
      />

      <section aria-labelledby="experiment-protocol-title" className={f.section} data-first="">
        <div className={f.split}>
          <h2 className={f.sectionTitle} id="experiment-protocol-title">
            Protocol
          </h2>
          <dl className={s.facts}>
            <div className={s.fact}>
              <dt>Protocol digest</dt>
              <dd>{experiment.protocol_digest}</dd>
            </div>
            <div className={s.fact}>
              <dt>Pack digest</dt>
              <dd data-empty={experiment.pack_checksum ? undefined : ""}>{experiment.pack_checksum ?? "not recorded"}</dd>
            </div>
            <div className={s.fact}>
              <dt>Snapshot seal</dt>
              <dd data-empty={experiment.snapshot_manifest_digest ? undefined : ""}>
                {experiment.snapshot_manifest_digest ?? "not recorded"}
              </dd>
            </div>
            <div className={s.fact}>
              <dt>Pinned baseline</dt>
              <dd data-empty={experiment.baseline_run_id ? undefined : ""}>
                {experiment.baseline_run_id ? (
                  <Link className={f.link} href={`/runs/${experiment.baseline_run_id}`}>
                    {experiment.baseline_run_id}
                  </Link>
                ) : (
                  "not set"
                )}
              </dd>
            </div>
            <div className={s.fact}>
              <dt>Visibility</dt>
              <dd>{experiment.visibility}</dd>
            </div>
            <div className={s.fact}>
              <dt>Created</dt>
              <dd>{stamp(experiment.created_at)}</dd>
            </div>
          </dl>
        </div>
      </section>

      <section aria-labelledby="experiment-variants-title" className={f.section}>
        <div className={f.sectionHead}>
          <h2 className={f.sectionTitle} id="experiment-variants-title">
            Variants
          </h2>
          <p className={f.sectionNote}>
            Only protocol-compatible, policy-eligible runs contribute to aggregate metrics.
          </p>
        </div>
        {experiment.aggregates.length ? (
          <Capped cap={VARIANT_CAP} className={s.list} noun="variants">
            {experiment.aggregates.map((aggregate) => {
              const validated = metric(aggregate.metrics, "validated_case_rate");
              const measured = Boolean(validated && validated.mean !== null);
              return (
                <li className={s.variant} key={aggregate.variant.id}>
                  <div className={s.variantId}>
                    <p className={s.variantName}>{aggregate.variant.name}</p>
                    <p className={s.meta}>
                      {aggregate.variant.reviewer}:{aggregate.variant.model || "default"} · config{" "}
                      {aggregate.variant.reviewer_config_sha256?.slice(0, 12) ?? "missing"}
                    </p>
                    <p className={s.meta}>{aggregate.variant.role}</p>
                  </div>
                  <div className={s.headline}>
                    <p className={s.rate} data-empty={measured ? undefined : ""}>
                      {formatMetric(validated)}
                    </p>
                    <p className={s.meta}>validated case rate over eligible runs</p>
                    {validated?.numerator != null && validated.denominator ? (
                      <p className={s.meta}>
                        {validated.numerator} of {count(validated.denominator, "case result")} repaired
                      </p>
                    ) : null}
                    <p className={s.meta}>95% CI {formatInterval(validated)}</p>
                  </div>
                  <dl className={s.stats}>
                    <div className={s.stat}>
                      <dt>Trials</dt>
                      <dd>
                        {aggregate.policy_eligible_run_count}/{aggregate.run_count} eligible
                      </dd>
                    </div>
                    <div className={s.stat}>
                      <dt>Runner-attested</dt>
                      <dd>{count(aggregate.runner_attested_run_count, "run")}</dd>
                    </div>
                    <div className={s.stat}>
                      <dt>All attempts</dt>
                      <dd>{formatRate(aggregate.attempted_validated_case_rate)}</dd>
                    </div>
                    <div className={s.stat}>
                      <dt>Change from baseline</dt>
                      <dd>{formatDelta(aggregate.validated_case_rate_delta_vs_baseline)}</dd>
                    </div>
                    <div className={s.stat}>
                      <dt>Paired p</dt>
                      <dd>
                        {aggregate.paired_validation_p_value === null ? "unavailable" : aggregate.paired_validation_p_value.toFixed(3)} · n=
                        {aggregate.paired_trial_count}
                      </dd>
                    </div>
                    <div className={s.stat}>
                      <dt>Detection F-beta</dt>
                      <dd>{formatMetric(metric(aggregate.metrics, "detection_f_beta"))}</dd>
                    </div>
                    <div className={s.stat}>
                      <dt>Test pass rate</dt>
                      <dd>{formatMetric(metric(aggregate.metrics, "test_pass_rate"))}</dd>
                    </div>
                    <div className={s.stat}>
                      <dt>Cost, latency</dt>
                      <dd>
                        ${aggregate.total_cost.toFixed(4)} · {(aggregate.total_latency_ms / 1000).toFixed(1)}s
                      </dd>
                    </div>
                  </dl>
                </li>
              );
            })}
          </Capped>
        ) : (
          <p className={s.empty}>No variants recorded.</p>
        )}
      </section>

      <section aria-labelledby="experiment-runs-title" className={f.section}>
        <div className={f.sectionHead}>
          <h2 className={f.sectionTitle} id="experiment-runs-title">
            Attached runs
          </h2>
          <p className={f.summary}>
            {count(experiment.runs.length, "run")} · {compatible} protocol compatible · {eligible} policy eligible · {attested}{" "}
            attestation verified
          </p>
        </div>
        {experiment.runs.length ? (
          <Capped cap={RUN_CAP} className={s.list} noun="runs">
            {experiment.runs.map((run) => {
              const variant = experiment.variants.find((item) => item.id === run.variant_id);
              return (
                <li className={s.trial} key={run.run_id}>
                  <span className={s.trialName}>
                    {variant?.name ?? run.variant_id} · trial {run.trial_index}
                  </span>
                  <Link className={s.runLink} href={`/runs/${run.run_id}`}>
                    {run.run_id}
                  </Link>
                  <span className={s.state}>
                    <Mark state={run.protocol_eligible ? "pass" : "fail"} />
                    {run.protocol_eligible
                      ? "protocol compatible"
                      : run.protocol_reasons.join(", ") || "protocol not compatible"}
                  </span>
                  <span className={s.state}>
                    <Mark state={run.trust_eligible ? "pass" : "fail"} />
                    {run.trust_eligible ? "policy eligible" : "inspect only"}
                  </span>
                  <span className={s.state}>
                    <Mark state={run.attestation_ok ? "pass" : run.attestation_ok === false ? "fail" : "unknown"} />
                    {run.attestation_ok ? "attestation verified" : "attestation not verified"}
                  </span>
                </li>
              );
            })}
          </Capped>
        ) : (
          <p className={s.empty}>No runs attached.</p>
        )}
      </section>
    </div>
  );
}

function metric(metrics: AggregateMetric[], name: string) {
  return metrics.find((item) => item.name === name);
}

function formatRate(value: number | null) {
  return value === null ? "not measured" : `${(value * 100).toFixed(1)}%`;
}

function formatDelta(value: number | null) {
  return value === null ? "unavailable" : `${value > 0 ? "+" : ""}${(value * 100).toFixed(1)} pp`;
}

function formatMetric(value: AggregateMetric | undefined) {
  if (!value || value.mean === null) return "not measured";
  if (value.name === "latency_per_case_ms") return `${value.mean.toFixed(1)} ms`;
  if (value.name === "false_positives_per_case") return value.mean.toFixed(2);
  return `${(value.mean * 100).toFixed(1)}%`;
}

function formatInterval(value: AggregateMetric | undefined) {
  if (!value || value.ci_low === null || value.ci_high === null) return "unavailable";
  return `${(value.ci_low * 100).toFixed(1)}–${(value.ci_high * 100).toFixed(1)}%`;
}
