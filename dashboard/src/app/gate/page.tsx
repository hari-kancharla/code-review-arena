"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { PageHeader } from "../../components/PageHeader";
import { Capped } from "../../components/forms/Capped";
import { CommandFrame } from "../../components/forms/Command";
import { CheckField, PickerField, StaticField, TextField } from "../../components/forms/Field";
import f from "../../components/forms/forms.module.css";
import type { Option } from "../../components/viz/Filters";
import { Mark } from "../../components/viz/Trace";
import { CaseSummary, postJson, trustReasonLabel } from "../../lib/api";
import type { MarkState } from "../../lib/trace";
import s from "./gate.module.css";

type Job = {
  id: string;
  status: "queued" | "running" | "completed" | "failed";
  run_id?: string | null;
  error?: string | null;
};

type GateResult = {
  run_status: string;
  comparability?: {
    eligible: boolean;
    reasons: string[];
  };
  case_results: Array<{
    case_id: string;
    deterministic_pass: boolean | null;
    execution_unavailable: boolean;
    execution_error?: string | null;
    execution_backend: string;
    tests_ran: boolean;
    test_evidence_scope: "candidate_influenced" | "runner_attested" | null;
    junit_report_sha256: string | null;
    junit_node_ids_sha256: string | null;
    patch_applied: boolean;
    validators_passed: boolean | null;
    failure_reasons: string[];
  }>;
};

type GateOutcome =
  | "Run incomplete"
  | "Not measured"
  | "No repair gate"
  | "Repair failed"
  | "Repair passed locally"
  | "Repair passed in Docker"
  | "Structural checks passed";

const packs = ["audit_v2", "audit_v1", "v1"] as const;
type Pack = (typeof packs)[number];

const packOptions: Option[] = packs.map((item) => ({ value: item, label: item }));

// Each reviewer with what it is, so the list explains the choice.
const reviewerOptions: Option[] = [
  { value: "custom-command", label: "custom-command · your local reviewer command" },
  { value: "docker-command", label: "docker-command · your reviewer in a hardened container" },
  { value: "control:perfect", label: "control:perfect · built-in deterministic control" },
];

// The mark for each outcome: purple for a repair that passed, hollow for one that
// failed, a dash where nothing was measured.
const outcomeMark: Record<GateOutcome, MarkState> = {
  "Repair passed in Docker": "repaired",
  "Repair passed locally": "repaired",
  "Structural checks passed": "pass",
  "Repair failed": "fail",
  "Not measured": "none",
  "Run incomplete": "none",
  "No repair gate": "none",
};

// The three outcomes in the CLI's words, as the quickstart defines them.
const outcomes: Array<{ mark: MarkState; name: string; text: string }> = [
  { mark: "repaired", name: "Repair passed", text: "The patch applied, the case's tests passed and the validators passed." },
  {
    mark: "fail",
    name: "Repair failed",
    text: "The patch did not apply, or the tests or validators failed. The reviewer may still have detected the bug.",
  },
  { mark: "none", name: "Not measured", text: "There is no execution-backed evidence for the case, so no result is reported." },
];

/** Reasons listed before "Show all". */
const REASON_CAP = 6;

const pause = (milliseconds: number) =>
  new Promise((resolve) => window.setTimeout(resolve, milliseconds));

export default function GatePage() {
  const [pack, setPack] = useState<Pack>("audit_v2");
  const [cases, setCases] = useState<CaseSummary[]>([]);
  const [caseId, setCaseId] = useState("");
  const [reviewer, setReviewer] = useState("custom-command");
  const [command, setCommand] = useState("");
  const [dockerImage, setDockerImage] = useState("");
  const [model, setModel] = useState("");
  const [allowLocal, setAllowLocal] = useState(false);
  const [loadingCases, setLoadingCases] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [job, setJob] = useState<Job | null>(null);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [result, setResult] = useState<GateResult | null>(null);

  useEffect(() => {
    let active = true;
    setLoadingCases(true);
    setLoadError(null);
    fetch(`/api/arena/cases?benchmark_set=${pack}`)
      .then(async (response) => {
        if (!response.ok) throw new Error(`API request failed: ${response.status}`);
        return (await response.json()) as CaseSummary[];
      })
      .then((items) => {
        if (!active) return;
        setCases(items);
        setCaseId(items[0]?.id ?? "");
      })
      .catch((error: unknown) => {
        if (active) setLoadError(error instanceof Error ? error.message : "API unavailable");
      })
      .finally(() => {
        if (active) setLoadingCases(false);
      });
    return () => {
      active = false;
    };
  }, [pack]);

  const selectedCase = useMemo(
    () => cases.find((item) => item.id === caseId),
    [caseId, cases],
  );
  const caseOptions = useMemo<Option[]>(
    () => cases.map((item) => ({ value: item.id, label: item.id })),
    [cases],
  );

  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSubmitError(null);
    setJob(null);
    setResult(null);
    if (!caseId) {
      setSubmitError("Choose a case first.");
      return;
    }
    if (reviewer === "custom-command" && !command.trim()) {
      setSubmitError("A custom reviewer needs a command.");
      return;
    }
    if (reviewer === "docker-command" && !dockerImage.trim()) {
      setSubmitError("A Docker reviewer needs a local image.");
      return;
    }
    try {
      const created = await postJson<{ job_id: string }>("/runs", {
        benchmark_set: pack,
        case_id: caseId,
        reviewer,
        command: reviewer === "custom-command" ? command : undefined,
        docker_image: reviewer === "docker-command" ? dockerImage : undefined,
        model: model || undefined,
        mode: "full",
        allow_local_execution: allowLocal,
      });
      let current: Job = {
        id: created.job_id,
        status: "queued",
      };
      setJob(current);
      while (current.status === "queued" || current.status === "running") {
        await pause(500);
        const response = await fetch(`/api/arena/runs/jobs/${created.job_id}`);
        if (!response.ok) throw new Error(`Job request failed: ${response.status}`);
        current = (await response.json()) as Job;
        setJob(current);
      }
      if (current.status === "completed" && current.run_id) {
        const response = await fetch(`/api/arena/runs/${current.run_id}`);
        if (!response.ok) throw new Error(`Run trace request failed: ${response.status}`);
        setResult((await response.json()) as GateResult);
      }
    } catch (error: unknown) {
      setSubmitError(error instanceof Error ? error.message : "The gate could not start.");
    }
  }

  const completed = job?.status === "completed" && job.run_id;
  // The same choices the form would send, as the CLI takes them.
  const shellQuote = (value: string) => `'${value.replaceAll("'", `'\\''`)}'`;
  const commandExample = [
    `arena run benchmark_sets/${pack}`,
    `--case-id ${caseId || "<case-id>"}`,
    `--reviewer ${reviewer}`,
    reviewer === "custom-command" && command.trim() ? `--command ${shellQuote(command.trim())}` : null,
    reviewer === "docker-command" && dockerImage.trim() ? `--docker-image ${shellQuote(dockerImage.trim())}` : null,
    model.trim() ? `--model ${shellQuote(model.trim())}` : null,
    `--mode full${allowLocal ? " --allow-local-execution" : ""}`,
  ]
    .filter(Boolean)
    .join(" \\\n  ");

  const caseResult = result?.case_results[0];
  const hasCaseValidatorGate =
    caseResult?.validators_passed !== null && caseResult?.validators_passed !== undefined;
  const hasRepairGate = Boolean(
    selectedCase &&
      (selectedCase.validation.tests_required ||
        selectedCase.execution.run_tests ||
        selectedCase.validation.structural_validators.length > 0),
  ) || Boolean(caseResult?.tests_ran) || hasCaseValidatorGate;
  const gateOutcome: GateOutcome | null = !result || !caseResult
    ? null
    : result.run_status !== "complete"
      ? "Run incomplete"
      : caseResult.execution_unavailable
        ? "Not measured"
        : !hasRepairGate
          ? "No repair gate"
          : selectedCase?.validation.patch_required && !caseResult.patch_applied
            ? "Repair failed"
            : caseResult.deterministic_pass === false
              ? "Repair failed"
              : caseResult.deterministic_pass !== true
                ? "Not measured"
                : selectedCase?.execution.run_tests || caseResult.tests_ran
                  ? caseResult.test_evidence_scope === "candidate_influenced" &&
                      caseResult.junit_report_sha256 &&
                      caseResult.junit_node_ids_sha256
                    ? caseResult.execution_backend === "trusted-local"
                      ? "Repair passed locally"
                      : caseResult.execution_backend === "docker"
                        ? "Repair passed in Docker"
                        : "Not measured"
                    : "Not measured"
                  : caseResult.execution_backend === "none" && caseResult.validators_passed === true
                    ? "Structural checks passed"
                    : caseResult.execution_backend === "docker"
                      ? "Repair passed in Docker"
                      : caseResult.execution_backend === "trusted-local"
                        ? "Repair passed locally"
                        : "Not measured";

  const running = job?.status === "queued" || job?.status === "running";

  return (
    <div className={`${f.root} ${s.page}`}>
      <PageHeader
        eyebrow="Evaluate"
        title="Run one repair gate"
        description="Choose one case and one reviewer. The result is a decision about the proposed repair. It is not a leaderboard score."
      />
      <p className={s.intro}>
        The gate measures one reviewer’s patch against one pinned fixture. The public packs are small and authored, so
        use it to debug and validate a reviewer you already trust, not to rank models.
      </p>
      <div className={s.layout}>
        <div className={s.main}>
          <form onSubmit={submit}>
            <ol className={s.steps}>
              <li className={s.step}>
                <div className={s.stepHead}>
                  <span aria-hidden="true" className={s.stepIndex}>
                    01
                  </span>
                  <h2 className={s.stepTitle} id="gate-step-case">
                    Pack and case
                  </h2>
                </div>
                <div aria-labelledby="gate-step-case" className={s.controls} role="group">
                  <div className={s.pair}>
                    <PickerField
                      label="Pack"
                      onChange={(value) => setPack(value as Pack)}
                      options={packOptions}
                      value={pack}
                    />
                    {loadingCases ? (
                      <StaticField busy label="Case">
                        Loading cases…
                      </StaticField>
                    ) : caseOptions.length ? (
                      <PickerField label="Case" onChange={setCaseId} options={caseOptions} value={caseId} />
                    ) : (
                      <StaticField label="Case">No cases loaded</StaticField>
                    )}
                  </div>
                  {loadError ? (
                    <p className={f.notice} data-tone="error" role="alert">
                      <Mark state="fail" />
                      <span>Could not load cases: {loadError}. Check that the API is running.</span>
                    </p>
                  ) : null}
                  {selectedCase ? (
                    <div className={s.case}>
                      <p className={s.caseTitle}>{selectedCase.title}</p>
                      <p className={s.caseSummary}>{selectedCase.ground_truth_summary}</p>
                      <ul className={s.caseFacts}>
                        <li>Tests required: {selectedCase.validation.tests_required ? "yes" : "no"}</li>
                        <li>Patch required: {selectedCase.validation.patch_required ? "yes" : "no"}</li>
                        <li>Structural validators: {selectedCase.validation.structural_validators.length}</li>
                      </ul>
                    </div>
                  ) : null}
                </div>
              </li>

              <li className={s.step}>
                <div className={s.stepHead}>
                  <span aria-hidden="true" className={s.stepIndex}>
                    02
                  </span>
                  <h2 className={s.stepTitle} id="gate-step-reviewer">
                    Reviewer
                  </h2>
                </div>
                <div aria-labelledby="gate-step-reviewer" className={s.controls} role="group">
                  <PickerField label="Reviewer" onChange={setReviewer} options={reviewerOptions} value={reviewer} />
                  {reviewer === "custom-command" ? (
                    <TextField
                      label="Command"
                      multiline
                      onChange={setCommand}
                      placeholder="python reviewer.py {case_json}"
                      value={command}
                    />
                  ) : null}
                  {reviewer === "docker-command" ? (
                    <TextField
                      hint="The image must already exist locally. Arena never pulls an unvetted image."
                      label="Local Docker image"
                      onChange={setDockerImage}
                      placeholder="reviewer:local"
                      value={dockerImage}
                    />
                  ) : null}
                  <TextField label="Model (optional)" onChange={setModel} placeholder="model name" value={model} />
                </div>
              </li>

              <li className={s.step}>
                <div className={s.stepHead}>
                  <span aria-hidden="true" className={s.stepIndex}>
                    03
                  </span>
                  <h2 className={s.stepTitle} id="gate-step-execution">
                    Execution
                  </h2>
                </div>
                <div aria-labelledby="gate-step-execution" className={s.controls} role="group">
                  <CheckField
                    checked={allowLocal}
                    hint={
                    <>
                      Host execution is opt-in and not isolated. On the command line it is{" "}
                      <code className={f.flag}>--allow-local-execution</code>.
                    </>
                  }
                    label="Allow trusted-local execution"
                    onChange={setAllowLocal}
                  />
                </div>
              </li>

              <li className={s.step}>
                <div className={s.stepHead}>
                  <span aria-hidden="true" className={s.stepIndex}>
                    04
                  </span>
                  <h2 className={s.stepTitle} id="gate-step-run">
                    Run
                  </h2>
                </div>
                <div aria-labelledby="gate-step-run" className={s.controls} role="group">
                  <button className={f.primary} type="submit" disabled={Boolean(job && (job.status === "queued" || job.status === "running"))}>
                    {job?.status === "queued" || job?.status === "running" ? "Running the gate…" : "Run repair gate"}
                  </button>
                  {submitError ? (
                    <p className={f.notice} data-tone="error" role="alert">
                      <Mark state="fail" />
                      <span>{submitError}</span>
                    </p>
                  ) : null}
                  {job?.status === "failed" ? (
                    <p className={f.notice} data-tone="error" role="alert">
                      <Mark state="fail" />
                      <span>{job.error ?? "The job failed."}</span>
                    </p>
                  ) : null}
                  {running ? (
                    <p className={f.notice} role="status">
                      <Mark state="unknown" />
                      <span>
                        Job {job?.id} is {job?.status}.
                      </span>
                    </p>
                  ) : null}
                  {completed ? (
                    <p className={f.notice} role="status">
                      <Mark state="pass" />
                      <span>
                        Gate completed.{" "}
                        <Link className={f.link} href={`/runs/${job.run_id}`}>
                          Open the evidence trace
                        </Link>
                        .
                      </span>
                    </p>
                  ) : null}
                </div>
              </li>
            </ol>
          </form>
          <div aria-live="polite">
            {gateOutcome ? (
              <section aria-labelledby="gate-result-title" className={s.step} data-result="">
                <div className={s.stepHead}>
                  <span aria-hidden="true" className={s.stepIndex} />
                  <h2 className={s.stepTitle} id="gate-result-title">
                    Result
                  </h2>
                </div>
                <div className={s.controls}>
                  <p className={s.outcome}>
                    <Mark state={outcomeMark[gateOutcome]} />
                    <span>{gateOutcome}</span>
                  </p>
                  <p className={f.plain}>
                    {gateOutcome === "Repair passed in Docker"
                      ? "The patch passed the case's required machine-readable test evidence in Docker. This is a focused case result, not a population leaderboard."
                      : gateOutcome === "Repair passed locally"
                        ? "The patch passed under trusted-local execution. Treat this as a local debugging result, not an independently verified benchmark score."
                        : gateOutcome === "Structural checks passed"
                          ? "The patch passed the declared structural validators. No execution-backed repair claim is made."
                          : gateOutcome === "Repair failed"
                            ? "The reviewer produced a result, but the repair did not pass the required validation."
                            : gateOutcome === "Run incomplete"
                              ? "The run did not complete, so no repair decision is published."
                              : gateOutcome === "No repair gate"
                                ? "This case has no declared execution or structural repair gate, so no repair decision is published."
                                : "The harness could not obtain conclusive machine-readable validation evidence."}
                  </p>
                  {caseResult ? (
                    <ul aria-label="Gate evidence" className={s.evidence}>
                      <li>
                        <Mark state={caseResult.patch_applied ? "pass" : "fail"} />
                        <span>{caseResult.patch_applied ? "Patch applied" : "Patch not applied"}</span>
                      </li>
                      <li>
                        <Mark state={caseResult.tests_ran ? "pass" : "none"} />
                        <span>{caseResult.tests_ran ? "Tests ran" : "Tests did not run"}</span>
                        {caseResult.test_evidence_scope ? <span className={s.value}>{caseResult.test_evidence_scope}</span> : null}
                      </li>
                      <li>
                        <Mark state={caseResult.validators_passed === true ? "pass" : caseResult.validators_passed === false ? "fail" : "none"} />
                        <span>
                          {caseResult.validators_passed === true
                            ? "Validators passed"
                            : caseResult.validators_passed === false
                              ? "Validators failed"
                              : "Validators did not run"}
                        </span>
                      </li>
                      <li>
                        <Mark state={caseResult.execution_unavailable ? "fail" : caseResult.execution_backend === "none" ? "none" : "pass"} />
                        <span>{caseResult.execution_unavailable ? "Execution unavailable" : "Execution backend"}</span>
                        <span className={s.value}>
                          {caseResult.execution_error ? caseResult.execution_error : caseResult.execution_backend}
                        </span>
                      </li>
                    </ul>
                  ) : null}
                  {result?.comparability?.reasons.length ? (
                    <div className={s.reasons}>
                      <p className={s.reasonsHead}>Not leaderboard-comparable</p>
                      <Capped cap={REASON_CAP} className={s.reasonList} noun="reasons">
                        {result.comparability.reasons.map((reason) => (
                          <li key={reason}>{trustReasonLabel(reason)}</li>
                        ))}
                      </Capped>
                    </div>
                  ) : null}
                  {caseResult?.failure_reasons.length ? (
                    <div className={s.reasons}>
                      <p className={s.reasonsHead}>Failure reasons</p>
                      <Capped cap={REASON_CAP} className={s.reasonList} noun="reasons">
                        {caseResult.failure_reasons.map((reason) => (
                          <li key={reason}>{reason}</li>
                        ))}
                      </Capped>
                    </div>
                  ) : null}
                </div>
              </section>
            ) : null}
          </div>
        </div>

        <aside aria-label="Equivalent command" className={s.aside}>
          <CommandFrame command={commandExample} label="Equivalent command" />
          <div className={s.outcomes}>
            <p className={s.outcomesHead}>Possible outcomes</p>
            <ul>
              {outcomes.map((item) => (
                <li key={item.name}>
                  <Mark state={item.mark} />
                  <span className={s.outcomeName}>{item.name}</span>
                  <span className={s.outcomeText}>{item.text}</span>
                </li>
              ))}
            </ul>
          </div>
        </aside>
      </div>
    </div>
  );
}
