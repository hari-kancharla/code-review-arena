import type { ReactNode } from "react";

import { evidence } from "../../lib/homeEvidence";
import { DiffView } from "./DiffView";
import { PipelineNav, type PipelineStage } from "./PipelineNav";
import s from "./Pipeline.module.css";

const short = (hash: string | null) => (hash ? hash.slice(0, 12) : "not recorded");

function Card({
  stage,
  index,
  status,
  tone = "neutral",
  children,
}: {
  stage: PipelineStage;
  index: number;
  status: string;
  tone?: "neutral" | "pass" | "fail" | "repaired";
  children: ReactNode;
}) {
  return (
    <article className={s.card} data-reveal="rise" data-stage={stage.id} data-theme="dark" id={`stage-${stage.id}`}>
      <header className={s.cardHead}>
        <span className={s.cardIndex}>{String(index + 1).padStart(2, "0")}</span>
        <h3>{stage.label}</h3>
        <span className={s.chip} data-tone={tone}>
          {status}
        </span>
      </header>
      {/* Shown on small screens, where the sticky list is not beside the card. */}
      <p className={s.cardDetail}>{stage.detail}</p>
      <div className={s.cardBody}>{children}</div>
    </article>
  );
}

export function Pipeline() {
  const featured = evidence.featured_case;
  // The keyword gamer passes the first three steps and fails the rest, so it shows every stage.
  const run = evidence.reviewers.find((r) => r.id === "control:keyword_gamer") ?? evidence.reviewers[0];
  const reference = evidence.reviewers.find((r) => r.id === "reference-patch");
  const result = run.cases.find((c) => c.case_id === featured.id);
  const finding = run.featured.finding;
  const validator = run.featured.validator_results[0];

  const stages: PipelineStage[] = [
    {
      id: "payload",
      label: "Blind payload",
      detail: "The reviewer receives the case id, stack, diff and a bounded set of relevant files. It does not receive the title, description, severity, ground truth or any test output.",
    },
    {
      id: "review",
      label: "Reviewer output",
      detail: "The reviewer returns structured findings and an optional patch. The response is parsed against a versioned JSON schema.",
    },
    {
      id: "apply",
      label: "Patch application",
      detail: "The patch is applied with git apply to a copied workspace. A patch that touches the case's tests, pytest config or protected paths is rejected.",
    },
    {
      id: "tests",
      label: "Tests",
      detail: "The case's tests run with an allowlisted environment and resource limits.",
    },
    {
      id: "validators",
      label: "Validators",
      detail: "Structural validators run comment-stripped lexical and AST checks on the patched code, so a comment that mentions the fix does not pass. They are heuristics.",
    },
    {
      id: "verdict",
      label: "Scores",
      detail: "Detection and validation are reported as two numbers. A reviewer can score 1.000 on the first and 0.000 on the second.",
    },
  ];

  return (
    <section aria-labelledby="pipeline-title" className={`ui-band ${s.root}`} data-nav-theme="light">
      <div className={`ui-container ${s.grid}`}>
        <div className={s.aside}>
          <div className={s.sticky}>
            <p className="ui-eyebrow" data-reveal="">
              <span aria-hidden="true">02</span>
              Worked example
            </p>
            <h2 className={`ui-h2 ${s.title}`} id="pipeline-title">
              <span data-reveal="line">
                <span>How a case is scored</span>
              </span>
            </h2>
            <p className={s.caseLine} data-delay="200" data-reveal="">
              Reviewer <b>{run.id}</b> on case <b>{featured.id}</b>, run <b>{run.run_id}</b>.
            </p>
            <PipelineNav stages={stages} />
          </div>
        </div>

        <div className={s.cards}>
          <Card index={0} stage={stages[0]} status="reviewer input">
            <DiffView diff={featured.diff} />
          </Card>

          <Card index={1} stage={stages[1]} status={result?.detected ? "bug detected" : "missed"} tone={result?.detected ? "pass" : "fail"}>
            {finding ? (
              <dl className={s.kv}>
                <div>
                  <dt>title</dt>
                  <dd>{finding.title}</dd>
                </div>
                <div>
                  <dt>file</dt>
                  <dd>
                    {finding.file}:{finding.line_start}-{finding.line_end}
                  </dd>
                </div>
                <div>
                  <dt>severity</dt>
                  <dd>{finding.severity}</dd>
                </div>
                <div>
                  <dt>confidence</dt>
                  <dd>{finding.confidence.toFixed(2)}</dd>
                </div>
                <div>
                  <dt>suggested_fix</dt>
                  <dd>{finding.suggested_fix}</dd>
                </div>
              </dl>
            ) : (
              <p className={s.note}>No finding returned.</p>
            )}
          </Card>

          <Card index={2} stage={stages[2]} status={result?.patch_applied ? "applied cleanly" : "did not apply"} tone={result?.patch_applied ? "pass" : "fail"}>
            <DiffView diff={run.featured.patch} empty="No patch was proposed." />
            <p className={s.trees}>
              <span>tree {short(run.featured.patch_baseline_tree)}</span>
              <i aria-hidden="true">→</i>
              <span>tree {short(run.featured.patch_result_tree)}</span>
            </p>
          </Card>

          <Card index={3} stage={stages[3]} status={result?.tests_passed ? "tests passed" : "tests failed"} tone={result?.tests_passed ? "pass" : "fail"}>
            <pre className={s.output}>
              {`$ ${featured.test_command}\n`}
              {run.featured.test_tail || "Tests did not run."}
            </pre>
          </Card>

          <Card
            index={4}
            stage={stages[4]}
            status={result?.validators_passed ? "validator passed" : "validator failed"}
            tone={result?.validators_passed ? "pass" : "fail"}
          >
            {validator ? (
              <dl className={s.kv}>
                <div>
                  <dt>validator</dt>
                  <dd>{validator.name}</dd>
                </div>
                <div>
                  <dt>passed</dt>
                  <dd>{String(validator.passed)}</dd>
                </div>
                <div>
                  <dt>message</dt>
                  <dd>{validator.message}</dd>
                </div>
              </dl>
            ) : (
              <p className={s.note}>No structural validator ran.</p>
            )}
          </Card>

          <Card index={5} stage={stages[5]} status={result?.pass ? "repair passed" : "repair failed"} tone={result?.pass ? "repaired" : "fail"}>
            <div className={s.verdict}>
              <div>
                <p className="ui-label">detection_f_beta</p>
                <p className={s.figure}>{run.metrics.detection_f_beta.toFixed(3)}</p>
                <p className={s.figureNote}>
                  {run.metrics.bugs_found} of {run.metrics.case_count} seeded bugs detected
                </p>
              </div>
              <div data-zero={run.metrics.validated_case_rate === 0 ? "" : undefined}>
                <p className="ui-label">validated_case_rate</p>
                <p className={s.figure}>{run.metrics.validated_case_rate.toFixed(3)}</p>
                <p className={s.figureNote}>
                  {run.metrics.validated_passes} of {run.metrics.case_count} patches passed every gate
                </p>
              </div>
            </div>
            {reference ? (
              <p className={s.note}>
                On the same {reference.metrics.case_count} cases, <b>{reference.id}</b> repairs{" "}
                {reference.metrics.validated_passes} of {reference.metrics.case_count}.
              </p>
            ) : null}
          </Card>
        </div>
      </div>
    </section>
  );
}
