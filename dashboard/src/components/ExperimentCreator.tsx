"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { FormEvent, useMemo, useState } from "react";
import type { ExperimentDetail, RunSummary } from "../lib/api";
import { stamp } from "../lib/dates";
import { PickerField, TextField } from "./forms/Field";
import f from "./forms/forms.module.css";
import type { Option } from "./viz/Filters";
import { Mark } from "./viz/Trace";

const visibilities: Option[] = [
  { value: "private", label: "Private" },
  { value: "public", label: "Public metadata" },
];

const reviewerOf = (run: RunSummary) => (run.model ? `${run.reviewer}:${run.model}` : run.reviewer);

/**
 * One option per saved run: reviewer, pack and completion time, which is also what
 * the picker's type-ahead box narrows on. Runs that would read the same to the
 * minute get their seconds as well.
 */
function baselineOptions(runs: RunSummary[]): Option[] {
  const labels = runs.map((run) => `${reviewerOf(run)} · ${run.benchmark_set} · ${stamp(run.completed_at)}`);
  const seen = new Map<string, number>();
  for (const label of labels) seen.set(label, (seen.get(label) ?? 0) + 1);
  return runs.map((run, index) => ({
    value: run.id,
    label: (seen.get(labels[index]) ?? 0) > 1 ? `${labels[index]}:${run.completed_at.slice(17, 19)}` : labels[index],
  }));
}

export function ExperimentCreator({ runs }: { runs: RunSummary[] }) {
  const router = useRouter();
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [baselineRunId, setBaselineRunId] = useState(runs[0]?.id ?? "");
  const [visibility, setVisibility] = useState<"private" | "public">("private");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const options = useMemo(() => baselineOptions(runs), [runs]);

  const submit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setSubmitting(true);
    setError(null);
    try {
      const response = await fetch("/api/arena/experiments", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ name, description, baseline_run_id: baselineRunId, visibility }),
      });
      const payload = (await response.json()) as ExperimentDetail & { detail?: string };
      if (!response.ok) throw new Error(payload.detail ?? `Request failed (${response.status})`);
      router.push(`/experiments/${payload.id}`);
      router.refresh();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Experiment creation failed");
      setSubmitting(false);
    }
  };

  if (!runs.length) return null;

  const baseline = runs.find((run) => run.id === baselineRunId);

  return (
    <section aria-labelledby="experiment-creator-title" className={f.section}>
      <div className={f.split}>
        <div className={f.splitHead}>
          <h2 className={f.sectionTitle} id="experiment-creator-title">
            New experiment
          </h2>
          <p className={f.sectionNote}>
            The baseline run pins the measurement protocol. Candidate trials attach only when their protocol matches it.
          </p>
        </div>
        <form className={f.splitBody} onSubmit={submit}>
          <TextField face="sans" label="Name" maxLength={120} onChange={setName} required value={name} />
          <PickerField
            hint={
              baseline ? (
                <>
                  Run{" "}
                  <Link className={`${f.link} ${f.tap}`} href={`/runs/${baseline.id}`}>
                    {baseline.id}
                  </Link>
                  {baseline.run_status ? ` · ${baseline.run_status}` : ""}
                </>
              ) : undefined
            }
            hintFace="mono"
            label="Baseline run"
            onChange={setBaselineRunId}
            options={options}
            value={baselineRunId}
          />
          <PickerField
            label="Visibility"
            onChange={(value) => setVisibility(value as "private" | "public")}
            options={visibilities}
            value={visibility}
          />
          <TextField
            face="sans"
            label="Description (optional)"
            maxLength={2000}
            multiline
            onChange={setDescription}
            rows={3}
            value={description}
          />
          {error ? (
            <p className={f.notice} data-tone="error" role="alert">
              <Mark state="fail" />
              <span>{error}</span>
            </p>
          ) : null}
          <button className={f.primary} disabled={submitting || !name.trim() || !baselineRunId} type="submit">
            {submitting ? "Creating…" : "Create experiment"}
          </button>
        </form>
      </div>
    </section>
  );
}
