import { SectionIndex } from "../../components/chrome/SectionIndex";
import { EvaluationFlow, type FlowCounts } from "../../components/methodology/EvaluationFlow";
import { PageHeader } from "../../components/PageHeader";
import { evidence, type StageResult } from "../../lib/homeEvidence";
import { CONTROL_BASELINE_NOTE } from "../../lib/reviewers";
import s from "./methodology.module.css";


export const metadata = { title: "Methodology" };

// Evaluation flow counts, summed over every reviewer and case in the recorded
// evidence when this page is rendered on the server. Nothing here is typed in.
const flowCases = evidence.reviewers.flatMap((reviewer) => reviewer.cases);
const countCases = (test: (result: StageResult) => boolean) => flowCases.filter(test).length;
// Tests and validators run in parallel on an applied patch. A case with no
// validators passes on its tests alone.
const passedChecks = (result: StageResult) =>
  result.tests_passed === true && (result.validators_passed === true || !result.validators_ran);
const flowCounts: FlowCounts = {
  total: flowCases.length,
  detected: countCases((result) => result.detected),
  withPatch: countCases((result) => result.patch_provided),
  applied: countCases((result) => result.patch_applied),
  testsPassed: countCases((result) => result.patch_applied && result.tests_passed === true),
  validatorsPassed: countCases((result) => result.patch_applied && result.validators_passed === true),
  passedBoth: countCases((result) => result.patch_applied && passedChecks(result)),
  repaired: countCases((result) => result.pass),
  noPatch: countCases((result) => !result.patch_provided),
  notApplied: countCases((result) => result.patch_provided && !result.patch_applied),
  failedChecks: countCases((result) => result.patch_applied && !passedChecks(result)),
};
const flowReviewers = evidence.reviewers.every((reviewer) => reviewer.kind === "control") ? "built-in controls" : "reviewers";
const flowSource = `${evidence.pack.id}, ${evidence.reviewers.length} ${flowReviewers} \u00d7 ${evidence.pack.cases.length} cases`;

const sections = [
  [
    "1. What is measured",
    "A run records detection, localization, patch availability, patch application, tests, structural validation, false positives, cost, and latency.",
  ],
  [
    "2. Detection vs validation",
    "Detection measures whether the reviewer found the seeded bug. Validation measures whether its patch applied and passed the case's tests and validators.",
  ],
  [
    "3. Case design",
    "Cases are seeded pull-request fixtures with known failure behavior, expected files, execution requirements, and validation criteria.",
  ],
  [
    "4. Reviewer-visible context",
    "Reviewer inputs include the pull-request diff and relevant files. Ground truth, validators, and reference patches are not sent to the reviewer.",
  ],
  [
    "5. Patch application",
    "Suggested unified diffs are applied to copied run workspaces. A patch that cannot apply cleanly fails the validation path.",
  ],
  [
    "6. Test execution",
    "Cases can require fixture-owned regression tests after patch application. Local execution is explicit and opt-in.",
  ],
  [
    "7. Structural validators",
    "Validators check repair properties such as tenant scoping, idempotency, event ordering, citation grounding, and API contract behavior.",
  ],
  [
    "8. Metrics",
    "The primary full-mode ranking metric is validated_case_rate. Supporting metrics expose the review-accuracy, repair-success, and trustworthiness dimensions, plus detection, patch apply, test pass, validator pass, false positives, cost, and latency.",
  ],
  [
    "9. Repeatability and provenance",
    "An experiment keeps every attempt made under one protocol, with the baseline run fixed. It reports the spread across attempts and which cases changed outcome. Runs can carry a runner attestation, and packs a signed publisher release.",
  ],
  [
    "10. Baselines",
    "Deterministic controls exercise known success paths, detection-only behavior, malformed patches, missing patches, and custom command integration.",
  ],
  [
    "11. Limitations",
    "The benchmark is curated and small. Validators are hand-authored. Tests do not prove all correctness. Valid fixes may fail if validators are narrow. A signed record proves integrity and origin, not that a run is free from benchmark contamination.",
  ],
];
const baselines: { reviewer: string; model?: string; purpose: string }[] = [
  {
    reviewer: "reference-patch",
    purpose: "Proposes each case's known-good reference.patch.",
  },
  {
    reviewer: "control",
    model: "perfect_patch",
    purpose: "Success control. Supplies a correct patch, so every stage should pass.",
  },
  {
    reviewer: "control",
    model: "keyword_gamer",
    purpose: "Adds a comment with the right keywords. Changes no behavior.",
  },
  {
    reviewer: "control",
    model: "bad_patch",
    purpose: "Supplies a patch that does not fix the bug.",
  },
  {
    reviewer: "control",
    model: "detects_no_patch",
    purpose: "Detects the bug and proposes no patch.",
  },
  {
    reviewer: "control",
    model: "malformed_patch",
    purpose: "Returns malformed patch output that is not a unified diff.",
  },
  {
    reviewer: "custom-command",
    purpose:
      "Runs an external reviewer command through structured input and output.",
  },
];

// Each entry is "N. Title": the number becomes the gutter label, the rest the heading.
const chapters = sections.map(([heading, copy], index) => ({
  id: `section-${index + 1}`,
  number: String(index + 1).padStart(2, "0"),
  title: heading.replace(/^\d+\.\s*/, ""),
  copy,
}));

export default function MethodologyPage() {
  return (
    <>
      <PageHeader
        eyebrow="Methodology"
        title="Methodology"
        description="How Code Review Arena scores a reviewer's findings and tests its patch."
      />

      <section aria-labelledby="flow-title" className={s.flow}>
        <h2 className={s.flowTitle} id="flow-title">
          Evaluation flow
        </h2>
        <EvaluationFlow counts={flowCounts} source={flowSource} />
      </section>

      <div className={s.reading}>
        <aside className={s.aside}>
          <SectionIndex items={chapters.map((chapter) => ({ id: chapter.id, label: chapter.title }))} />
        </aside>
        <div className={s.chapters}>
          {chapters.map((chapter) => (
            <section aria-labelledby={`${chapter.id}-title`} className={s.chapter} data-reveal="" id={chapter.id} key={chapter.id}>
              <span aria-hidden="true" className={s.number}>
                {chapter.number}
              </span>
              <h2 id={`${chapter.id}-title`}>{chapter.title}</h2>
              <p>{chapter.copy}</p>
            </section>
          ))}
        </div>
      </div>

      <section aria-labelledby="baselines-title" className={s.baselines}>
        <div className={s.baselinesHead}>
          <h2 id="baselines-title">Baseline controls</h2>
          <p>{CONTROL_BASELINE_NOTE}</p>
        </div>
        <div aria-label="Table" className="table-scroll" role="region" tabIndex={0}>
          <table className="data-table">
            <thead>
              <tr>
                <th>Reviewer</th>
                <th>Purpose</th>
              </tr>
            </thead>
            <tbody>
              {baselines.map((item) => (
                <tr key={`${item.reviewer}:${item.model ?? ""}`}>
                  <td>
                    <span className="reviewer-name">
                      <strong>{item.model ? `${item.reviewer}:${item.model}` : item.reviewer}</strong>
                    </span>
                  </td>
                  <td>{item.purpose}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section aria-labelledby="scope-title" className={s.scope}>
        <h2 id="scope-title">Scope</h2>
        <p>
          Code Review Arena is a local audit harness, not a large-scale public
          ranking. Large public benchmarks evaluate different things, often at
          broader scale. This project focuses on local execution-backed
          validation of patch outputs, paired evidence, and explicit provenance
          rather than presenting a single resolved percentage as a universal
          measure of coding-agent quality.
        </p>
      </section>
    </>
  );
}
