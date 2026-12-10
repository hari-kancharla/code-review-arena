import type { ReactNode } from "react";

import type { CaseTrace } from "../lib/api";
import type { MarkState } from "../lib/trace";
import { CodeFrame } from "./casetrace/CodeFrame";
import { EvidenceTabs, type EvidenceTab } from "./casetrace/EvidenceTabs";
import { Hash } from "./casetrace/Hash";
import s from "./casetrace/casetrace.module.css";
import { buildStages, isUnifiedDiff, lineMatchLabel, patchStats, plural, type StageModel } from "./casetrace/stages";
import type { RunMode, TraceRecord } from "./casetrace/types";
import { FindingCard } from "./FindingCard";
import { DiffView } from "./home/DiffView";
import { Mark } from "./viz/Trace";

/** Findings listed before "Show all" would be needed; one case rarely returns more. */
const FINDINGS_SHOWN = 6;

/**
 * The evidence for one reviewer on one case, one tab per kind of record: findings,
 * the proposed patch and how it applied, test output, validator results, the pull
 * request diff, scoring, and the reviewer's raw response when the run kept it.
 */
export function TraceTabs({ result, mode = null }: { result: CaseTrace; mode?: RunMode }) {
  const record = result as TraceRecord;
  const model = buildStages(record, mode);
  const stage = (name: string) => model.stages.find((item) => item.name === name)!;
  const mark = (name: string) => ({ state: stage(name).state, word: stage(name).word });

  const findings = record.scored_findings;
  const matched = findings.filter((item) => item.is_true_positive).length;
  const validators = record.validator_results;
  const response = record.response ?? null;

  const tabs: EvidenceTab[] = [
    {
      id: "findings",
      label: "Findings",
      mark: mark("Detected"),
      fact: findings.length ? `${matched} of ${findings.length} matched` : "none",
      panel: <FindingsPanel record={record} />,
    },
    {
      id: "patch",
      label: "Patch",
      mark: record.patch_provided ? mark("Applied") : mark("Patch"),
      fact: record.patch_provided ? stage("Applied").word : stage("Patch").word,
      panel: <PatchPanel model={model} record={record} />,
    },
    {
      id: "tests",
      label: "Tests",
      mark: mark("Tests"),
      fact: stage("Tests").word,
      panel: <TestsPanel model={model} record={record} />,
    },
    {
      id: "validators",
      label: "Validators",
      mark: mark("Validators"),
      fact: validators.length
        ? `${validators.filter((item) => item.passed).length} of ${validators.length} passed`
        : model.error
          ? "not recorded"
          : "none ran",
      panel: <ValidatorsPanel model={model} record={record} />,
    },
    {
      id: "diff",
      label: "PR diff",
      fact: record.diff ? undefined : "withheld",
      panel: <DiffPanel record={record} />,
    },
    {
      id: "scoring",
      label: "Scoring",
      fact: `${record.breakdown.total.toFixed(1)}/100`,
      panel: <ScoringPanel record={record} />,
    },
  ];
  if (response) {
    tabs.push({
      id: "response",
      label: "Raw response",
      fact: response.parse_status ?? undefined,
      panel: <ResponsePanel record={record} />,
    });
  }

  return (
    <section aria-labelledby="evidence-title" className={s.root}>
      <EvidenceTabs
        heading={
          <h2 className={s.sectionTitle} id="evidence-title">
            Evidence
          </h2>
        }
        label="Evidence"
        tabs={tabs}
      />
    </section>
  );
}

/* ---- Shared pieces ------------------------------------------------------------ */

function PanelHead({ title, facts }: { title: string; facts?: Array<string | null | false | undefined> }) {
  const shown = (facts ?? []).filter((fact): fact is string => Boolean(fact));
  return (
    <header className={s.panelHead}>
      <h3>{title}</h3>
      {shown.length ? (
        <p>
          {shown.map((fact) => (
            <span key={fact}>{fact}</span>
          ))}
        </p>
      ) : null}
    </header>
  );
}

function Fact({ name, children }: { name: string; children: ReactNode }) {
  return (
    <div>
      <dt>{name}</dt>
      <dd>{children}</dd>
    </div>
  );
}

/** Why a stage has no record, in one sentence. */
function missing(model: StageModel, record: TraceRecord, what: "patch" | "tests" | "validators"): string {
  if (model.error) return "The case stopped on an execution error, so no stage recorded a result.";
  if (model.review) return "Review mode asks for findings only, so no patch was proposed, applied or tested.";
  if (!record.patch_provided) return "The reviewer proposed no patch, so nothing was applied or tested.";
  if (!record.patch_applied) return "The patch did not apply, so the tests and validators did not run.";
  if (what === "tests") return "The patch applied, but no test run was recorded for it.";
  return "The patch applied, but no structural validator ran for this case.";
}

const words = (value: string) => value.replaceAll("_", " ");
const yesNo = (value: boolean | null | undefined) => (value == null ? "not recorded" : value ? "yes" : "no");

export function Stage({
  label,
  passed,
  applicable = true,
  skippedLabel = "Skipped",
}: {
  label: string;
  passed: boolean | null;
  applicable?: boolean;
  skippedLabel?: string;
}) {
  const state: MarkState = !applicable ? "none" : passed ? "pass" : "fail";
  return (
    <div className={`${s.root} ${s.stage}`}>
      <span className={s.stageLabel}>{label}</span>
      <span className={s.state}>
        <Mark state={state} />
        {!applicable ? skippedLabel : passed ? "Pass" : "Fail"}
      </span>
    </div>
  );
}

function State({ state, children }: { state: MarkState; children: ReactNode }) {
  return (
    <span className={s.state}>
      <Mark state={state} />
      {children}
    </span>
  );
}

/* ---- Findings ----------------------------------------------------------------- */

function FindingsPanel({ record }: { record: TraceRecord }) {
  const findings = record.scored_findings;
  const shown = findings.slice(0, FINDINGS_SHOWN);
  const rest = findings.slice(FINDINGS_SHOWN);
  const card = (item: TraceRecord["scored_findings"][number], index: number) => (
    <li key={index}>
      <FindingCard
        evidenceStatus={item.evidence_status}
        finding={item.finding}
        neutral={item.is_neutral}
        reason={item.false_positive_reason}
        truePositive={item.is_true_positive}
      />
    </li>
  );
  return (
    <>
      <PanelHead
        facts={[
          plural(findings.length, "finding"),
          record.bugs_total != null ? `${record.bugs_matched ?? 0} of ${record.bugs_total} seeded ${record.bugs_total === 1 ? "bug" : "bugs"} matched` : null,
          `${plural(record.false_positive_count, "false positive")}`,
          findings.length ? (record.correct_file && record.correct_line ? "localized" : "not localized") : null,
          findings.length ? `line match: ${lineMatchLabel(record.line_match)}` : null,
          record.context_truncated ? "reviewer context was truncated" : null,
        ]}
        title="Reviewer findings"
      />
      {findings.length ? (
        <>
          <ol className={s.findings}>{shown.map(card)}</ol>
          {rest.length ? (
            <details className={s.more}>
              <summary>Show all {findings.length} findings</summary>
              <ol className={s.findings} start={FINDINGS_SHOWN + 1}>
                {rest.map((item, index) => card(item, index + FINDINGS_SHOWN))}
              </ol>
            </details>
          ) : null}
        </>
      ) : (
        <p className={s.missing}>
          No findings returned.
          {record.response?.invalid_output ? " The reviewer output was recorded as invalid, so there was nothing to score." : ""}
        </p>
      )}
    </>
  );
}

/* ---- Patch -------------------------------------------------------------------- */

function PatchPanel({ record, model }: { record: TraceRecord; model: StageModel }) {
  const patch = record.raw_suggested_patch;
  const stats = patch ? patchStats(patch) : null;
  const applied = model.stages.find((item) => item.name === "Applied")!;
  return (
    <>
      <PanelHead
        facts={[
          patch && stats ? `+${stats.added} -${stats.removed}` : null,
          record.touched_files.length ? plural(record.touched_files.length, "touched file") : null,
        ]}
        title="Suggested patch"
      />
      {!patch ? <p className={s.missing}>{record.patch_provided ? "A patch was recorded as provided, but its text was not stored." : missing(model, record, "patch")}</p> : null}
      <div className={s.split}>
        {patch ? (
          <CodeFrame label="Proposed patch" text={patch} what="patch">
            {isUnifiedDiff(patch) ? <DiffView diff={patch} /> : <pre className={s.raw}>{patch}</pre>}
          </CodeFrame>
        ) : null}
        <dl className={s.facts}>
          <Fact name="Apply result">
            <State state={applied.state}>
              {applied.state === "pass" ? "Applied" : applied.state === "fail" ? "Did not apply" : applied.state === "unknown" ? "Not recorded" : "No patch"}
            </State>
          </Fact>
          {record.patch_error ? (
            <Fact name="Patch error">
              <span className={s.pre}>{record.patch_error}</span>
            </Fact>
          ) : null}
          {record.touched_files.length ? (
            <Fact name="Touched files">
              {record.touched_files.map((file) => (
                <span className={s.path} key={file}>
                  {file}
                </span>
              ))}
            </Fact>
          ) : null}
          {record.patch_added?.length ? <Fact name="Files added">{record.patch_added.join(", ")}</Fact> : null}
          {record.patch_deleted?.length ? <Fact name="Files deleted">{record.patch_deleted.join(", ")}</Fact> : null}
          {record.patch_mode_changes?.length ? <Fact name="Mode changes">{record.patch_mode_changes.join(", ")}</Fact> : null}
          {record.patch_sha256 ? (
            <Fact name="Patch SHA-256">
              <Hash value={record.patch_sha256} />
            </Fact>
          ) : null}
          {record.patch_baseline_tree ? (
            <Fact name="Baseline tree">
              <Hash value={record.patch_baseline_tree} />
            </Fact>
          ) : null}
          {record.patch_result_tree ? (
            <Fact name="Result tree">
              <Hash value={record.patch_result_tree} />
            </Fact>
          ) : null}
          {record.patch_object_format ? <Fact name="Object format">{record.patch_object_format}</Fact> : null}
          {record.git_diagnostic ? (
            <Fact name="Git diagnostic">
              <span className={s.pre}>{record.git_diagnostic}</span>
            </Fact>
          ) : null}
        </dl>
      </div>
    </>
  );
}

/* ---- Tests -------------------------------------------------------------------- */

function TestsPanel({ record, model }: { record: TraceRecord; model: StageModel }) {
  const tests = model.stages.find((item) => item.name === "Tests")!;
  const stdout = record.test_stdout_tail || "";
  const stderr = record.test_stderr_tail || "";
  const before = record.test_output || "";
  const afterPatch = record.patch_applied && record.tests_ran;
  // The same tests, run on the case before the reviewer saw it.
  const preReview = (
    <CodeFrame label="Pre-review test output" meta="before the reviewer ran" text={before}>
      <pre className={s.raw}>{before}</pre>
    </CodeFrame>
  );
  return (
    <>
      <PanelHead
        facts={[tests.state === "pass" || tests.state === "fail" ? tests.fact : null, record.junit_test_count != null ? `${plural(record.junit_test_count, "test")} in the JUnit report` : null]}
        title="Test execution"
      />
      {tests.state === "none" || tests.state === "unknown" ? <p className={s.missing}>{missing(model, record, "tests")}</p> : null}
      {record.execution_error ? <p className={s.missing}>Execution error: {record.execution_error}</p> : null}
      <div className={s.split}>
        {stdout || stderr || before ? (
          <div className={s.stack}>
            {stdout ? (
              <CodeFrame
                label={afterPatch ? "Test output after the patch" : record.patch_applied ? "Test output" : "Test output without a patch"}
                meta="stdout tail"
                text={stdout}
              >
                <pre className={s.raw}>{stdout}</pre>
              </CodeFrame>
            ) : record.tests_ran ? (
              <p className={s.missing}>No stdout captured.</p>
            ) : null}
            {stderr ? (
              <CodeFrame label="Standard error" meta="stderr tail" text={stderr}>
                <pre className={s.raw}>{stderr}</pre>
              </CodeFrame>
            ) : null}
            {before && (stdout || stderr) ? (
              <details className={s.more}>
                <summary>Pre-review test output</summary>
                <div className={s.moreBody}>{preReview}</div>
              </details>
            ) : before ? (
              preReview
            ) : null}
          </div>
        ) : null}
        <dl className={s.facts}>
          <Fact name="Test status">
            <State state={tests.state}>
              {tests.state === "pass"
                ? "Passed"
                : tests.state === "fail"
                  ? "Failed"
                  : tests.state === "unknown"
                    ? "Not recorded"
                    : record.patch_applied
                      ? "Did not run"
                      : "No patch to test"}
            </State>
          </Fact>
          {record.test_evidence_scope ? <Fact name="Evidence scope">{record.test_evidence_scope.replaceAll("_", "-")}</Fact> : null}
          {record.junit_test_count != null ? <Fact name="JUnit tests">{record.junit_test_count}</Fact> : null}
          {record.junit_report_sha256 ? (
            <Fact name="JUnit report">
              <Hash value={record.junit_report_sha256} />
            </Fact>
          ) : null}
          {record.junit_node_ids_sha256 ? (
            <Fact name="JUnit node ids">
              <Hash value={record.junit_node_ids_sha256} />
            </Fact>
          ) : null}
          <Fact name="Test backend">{record.execution_backend}</Fact>
          <Fact name="Static analysis">{record.static_analysis_backend}</Fact>
          {record.execution_image_ref ? <Fact name="Test image">{record.execution_image_ref}</Fact> : null}
          {record.execution_image_digest ? (
            <Fact name="Image digest">
              <Hash value={record.execution_image_digest} />
            </Fact>
          ) : null}
          {record.execution_image_id ? (
            <Fact name="Image id">
              <Hash value={record.execution_image_id} />
            </Fact>
          ) : null}
          {record.pre_review_execution_attempted != null ? (
            <Fact name="Pre-review run">
              {record.pre_review_execution_attempted ? (record.pre_review_execution_backend ?? "attempted") : "not attempted"}
            </Fact>
          ) : null}
          {record.pre_review_execution_image_ref ? <Fact name="Pre-review image">{record.pre_review_execution_image_ref}</Fact> : null}
          {record.pre_review_execution_image_digest ? (
            <Fact name="Pre-review digest">
              <Hash value={record.pre_review_execution_image_digest} />
            </Fact>
          ) : null}
        </dl>
      </div>
    </>
  );
}

/* ---- Validators --------------------------------------------------------------- */

function ValidatorsPanel({ record, model }: { record: TraceRecord; model: StageModel }) {
  const results = record.validator_results;
  const named = record.validators_run.filter((name) => !results.some((item) => item.name === name));
  const passed = results.filter((item) => item.passed).length;
  return (
    <>
      <PanelHead facts={[results.length ? `${passed} of ${results.length} passed` : null]} title="Structural validators" />
      {results.length || named.length ? (
        <ul className={s.validators}>
          {results.map((item) => (
            <li key={item.name}>
              <Mark state={item.passed ? "pass" : "fail"} />
              <p className={s.validatorName}>
                {item.name}
                <span className="ui-visually-hidden">: {item.passed ? "passed" : "failed"}</span>
              </p>
              <div className={s.validatorBody}>
                <p>{item.message}</p>
                {item.evidence.length ? (
                  <ul>
                    {item.evidence.map((line) => (
                      <li key={line}>{line}</li>
                    ))}
                  </ul>
                ) : null}
                {item.error ? <p className={s.pre}>Error: {item.error}</p> : null}
              </div>
              <p className={s.validatorConfidence}>confidence {item.confidence.toFixed(2)}</p>
            </li>
          ))}
          {named.map((name) => (
            <li key={name}>
              <Mark state="unknown" />
              <p className={s.validatorName}>{name}</p>
              <div className={s.validatorBody}>
                <p>Listed as run, with no result recorded.</p>
              </div>
            </li>
          ))}
        </ul>
      ) : (
        <p className={s.missing}>No structural validators ran. {missing(model, record, "validators")}</p>
      )}
    </>
  );
}

/* ---- Pull request diff -------------------------------------------------------- */

function DiffPanel({ record }: { record: TraceRecord }) {
  const bug = record.ground_truth?.primary_bug;
  return (
    <>
      <PanelHead facts={[record.case_id, record.stack?.length ? record.stack.join(", ") : null]} title="Pull request diff" />
      {!record.diff ? <p className={s.missing}>The diff is left out because the pack has changed since this run.</p> : null}
      <div className={s.split}>
        {record.diff ? (
          <CodeFrame label="Seeded change" text={record.diff} what="diff">
            <DiffView diff={record.diff} />
          </CodeFrame>
        ) : null}
        <dl className={s.facts}>
          <Fact name="Category">{record.category}</Fact>
          <Fact name="Severity">{record.severity}</Fact>
          <Fact name="Expected files">
            {bug
              ? bug.files.map((file) => (
                  <span className={s.path} key={file.path}>
                    {file.path}
                    {file.line_ranges.length ? `:${file.line_ranges.map((range) => `${range.start}-${range.end}`).join(", ")}` : ""}
                  </span>
                ))
              : "Left out: the pack has changed since this run"}
          </Fact>
          {bug?.concepts.length ? <Fact name="Concepts">{bug.concepts.join(", ")}</Fact> : null}
        </dl>
      </div>
    </>
  );
}

/* ---- Scoring ------------------------------------------------------------------ */

function ScoringPanel({ record }: { record: TraceRecord }) {
  const b = record.breakdown;
  const parts: Array<[string, number, number]> = [
    ["Concept", b.concept_match, 35],
    ["File", b.file_match, 20],
    ["Line overlap", b.line_overlap, 15],
    ["Severity", b.severity_match, 10],
    ["Fix quality", b.fix_quality, 15],
    ["Precision", b.no_false_positives, 5],
  ];
  const penalties: Array<[string, number]> = [
    ["False positive penalty", b.false_positive_penalty],
    ["Invalid JSON penalty", b.invalid_json_penalty],
  ];
  const json = JSON.stringify(
    { scored_findings: record.scored_findings, breakdown: record.breakdown, failure_reasons: record.failure_reasons },
    null,
    2,
  );
  return (
    <>
      <PanelHead facts={[`${b.total.toFixed(1)}/100`]} title="Scoring breakdown" />
      <ul className={s.scores}>
        {parts.map(([label, value, max]) => (
          <li key={label}>
            <span className={s.scoreLabel}>{label}</span>
            <span aria-hidden="true" className={s.scoreBar}>
              <i style={{ width: `${Math.max(0, Math.min(1, value / max)) * 100}%` }} />
            </span>
            <span className={s.scoreValue}>
              {value.toFixed(1)}/{max}
            </span>
          </li>
        ))}
        {penalties
          .filter(([, value]) => value !== 0)
          .map(([label, value]) => (
            <li key={label}>
              <span className={s.scoreLabel}>{label}</span>
              <span />
              <span className={s.scoreValue}>{value.toFixed(1)}</span>
            </li>
          ))}
        <li className={s.scoreTotal}>
          <span className={s.scoreLabel}>Total</span>
          <span />
          <span className={s.scoreValue}>{b.total.toFixed(1)}/100</span>
        </li>
      </ul>
      <CodeFrame label="Scoring JSON" text={json} what="JSON">
        <pre className={s.raw}>{json}</pre>
      </CodeFrame>
    </>
  );
}

/* ---- Raw response ------------------------------------------------------------- */

function ResponsePanel({ record }: { record: TraceRecord }) {
  const response = record.response!;
  const raw = response.raw_response ?? "";
  const count = (value: number | null | undefined) => (value == null ? "not recorded" : String(value));
  return (
    <>
      <PanelHead facts={[response.parse_status ? `parse status: ${words(response.parse_status)}` : null]} title="Raw response" />
      {!raw ? <p className={s.missing}>The reviewer returned no output for this case.</p> : null}
      <div className={s.split}>
        {raw ? (
          <CodeFrame label="Reviewer output" meta="as received" text={raw} what="response">
            <pre className={`${s.raw} ${s.wrap}`}>{raw}</pre>
          </CodeFrame>
        ) : null}
        <dl className={s.facts}>
          <Fact name="Parse status">{response.parse_status ? words(response.parse_status) : "not recorded"}</Fact>
          <Fact name="Invalid output">{yesNo(response.invalid_output)}</Fact>
          <Fact name="Parse attempts">{count(response.parse_attempts)}</Fact>
          {response.parse_actions?.length ? <Fact name="Parse actions">{response.parse_actions.join(", ")}</Fact> : null}
          {response.parse_error_summary ? (
            <Fact name="Parse error">
              <span className={s.pre}>{response.parse_error_summary}</span>
            </Fact>
          ) : null}
          <Fact name="Findings received">{count(response.input_finding_count)}</Fact>
          <Fact name="Findings retained">{count(response.retained_finding_count)}</Fact>
          <Fact name="Findings dropped">{count(response.dropped_finding_count)}</Fact>
          <Fact name="Latency">{response.latency_ms == null ? "not recorded" : `${response.latency_ms} ms`}</Fact>
          <Fact name="Input tokens">{count(response.input_tokens)}</Fact>
          <Fact name="Output tokens">{count(response.output_tokens)}</Fact>
          <Fact name="Estimated cost">
            {response.estimated_cost == null ? "not recorded" : response.estimated_cost === 0 ? "$0" : `$${response.estimated_cost.toFixed(4)}`}
          </Fact>
          {response.tool_usage?.length ? <Fact name="Tool calls">{response.tool_usage.length}</Fact> : null}
        </dl>
      </div>
    </>
  );
}
