import Link from "next/link";

import { ExperimentCreator } from "../../components/ExperimentCreator";
import { PageHeader } from "../../components/PageHeader";
import { Capped } from "../../components/forms/Capped";
import { CommandFrame } from "../../components/forms/Command";
import f from "../../components/forms/forms.module.css";
import { ExperimentSummary, fetchJson, RunSummary } from "../../lib/api";
import { stamp } from "../../lib/dates";
import s from "./experiments.module.css";

/** Experiments listed before "Show all". */
const LIST_CAP = 12;

const CREATE_COMMAND = `curl -X POST http://localhost:8000/experiments \\\n  -H 'content-type: application/json' \\\n  -d '{"name":"Model comparison","baseline_run_id":"<run-id>"}'`;

const count = (n: number, noun: string) => `${n} ${noun}${n === 1 ? "" : "s"}`;

export const metadata = { title: "Experiments" };
export default async function ExperimentsPage() {
  const [experiments, runs] = await Promise.all([
    fetchJson<ExperimentSummary[]>("/experiments"),
    fetchJson<RunSummary[]>("/runs"),
  ]);
  const variants = experiments.reduce((sum, experiment) => sum + experiment.variant_count, 0);
  const attached = experiments.reduce((sum, experiment) => sum + experiment.run_count, 0);
  return (
    <div className={`${f.root} ${s.page}`}>
      <PageHeader
        eyebrow="Evaluate"
        title="Experiments"
        description="Repeated runs of one reviewer under one measurement protocol, compared against a pinned baseline run."
      />
      {experiments.length ? (
        <section aria-labelledby="experiments-list-title" className={f.section} data-first="">
          <div className={f.sectionHead}>
            <h2 className={f.sectionTitle} id="experiments-list-title">
              Recorded experiments
            </h2>
            <p className={f.summary}>
              {count(experiments.length, "experiment")} · {count(variants, "variant")} · {count(attached, "run")}
            </p>
          </div>
          <Capped cap={LIST_CAP} className={s.list} noun="experiments">
            {experiments.map((experiment) => (
              <li className={s.row} key={experiment.id}>
                <span className={s.identity}>
                  <Link className={s.name} href={`/experiments/${experiment.id}`}>
                    {experiment.name}
                  </Link>
                  <span className={s.desc}>{experiment.description || "No description"}</span>
                </span>
                <span className={s.detail}>
                  <span>{experiment.benchmark_set}</span>
                  <span>protocol {experiment.protocol_digest.slice(0, 12)}</span>
                  <span>
                    {count(experiment.variant_count, "variant")} · {count(experiment.run_count, "run")}
                  </span>
                  <span>{experiment.visibility}</span>
                  <time dateTime={experiment.created_at}>{stamp(experiment.created_at)}</time>
                </span>
                <span aria-hidden="true" className={s.arrow}>
                  →
                </span>
              </li>
            ))}
          </Capped>
        </section>
      ) : (
        <section aria-labelledby="experiments-list-title" className={f.section} data-first="">
          <div className={f.split}>
            <h2 className={f.sectionTitle} id="experiments-list-title">
              Recorded experiments
            </h2>
            <div className={f.splitBody}>
              <p className={f.plain}>
                No experiments recorded. Create one with the form below, or through POST /experiments with a saved
                baseline run.
              </p>
              <CommandFrame command={CREATE_COMMAND} label="POST /experiments" />
            </div>
          </div>
        </section>
      )}
      <ExperimentCreator runs={runs} />
      {!runs.length ? (
        <section aria-labelledby="experiment-creator-title" className={f.section}>
          <div className={f.split}>
            <h2 className={f.sectionTitle} id="experiment-creator-title">
              New experiment
            </h2>
            <p className={f.plain}>No runs are recorded. A new experiment needs one saved run to pin as its baseline.</p>
          </div>
        </section>
      ) : null}
    </div>
  );
}
