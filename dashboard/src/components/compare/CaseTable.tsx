import Link from "next/link";

import type { CaseComparison } from "../../lib/api";
import s from "./compare.module.css";

type Tone = "success" | "warning" | "danger" | "neutral";

/**
 * The per-case record as a plain table: validation, detection, localization and
 * false-positive transitions, per-bug attribution, which evidence changed, and links
 * to both runs' evidence.
 */
export function CaseTable({ cases, directional }: { cases: CaseComparison[]; directional: boolean }) {
  return (
    <div aria-label="Case table" className={s.scroll} role="region" tabIndex={0}>
      <table className={s.table}>
        <caption className="ui-visually-hidden">Each case in the baseline and candidate runs</caption>
        <thead>
          <tr>
            <th scope="col">Case</th>
            <th scope="col">Validation</th>
            <th scope="col">Detection</th>
            <th scope="col">Localization</th>
            <th scope="col">False positives</th>
            <th scope="col">Bug attribution</th>
            <th scope="col">Evidence diff</th>
            <th scope="col">Open</th>
          </tr>
        </thead>
        <tbody>
          {cases.map((item) => (
            <Row directional={directional} item={item} key={item.case_id} />
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Row({ item, directional }: { item: CaseComparison; directional: boolean }) {
  return (
    <tr>
      <th scope="row">
        <Link className={s.cellId} href={item.candidate ? item.candidate_evidence_url : item.baseline_evidence_url}>
          {item.case_id}
        </Link>
        <span className={s.sub}>
          {item.category} · {item.severity}
        </span>
        <span className={s.sub}>{failureDelta(item)}</span>
      </th>
      <td>
        <Transition tone={transitionTone(item.transition, directional)}>{transitionLabel(item.transition)}</Transition>
      </td>
      <td>
        <Transition tone={transitionTone(item.detection_transition, directional)}>
          {transitionLabel(item.detection_transition)}
        </Transition>
        <CaseState side="baseline" state={item.baseline} />
        <CaseState side="candidate" state={item.candidate} />
        <FindingDelta item={item} />
      </td>
      <td>
        <Transition tone={transitionTone(item.localization_transition, directional)}>
          {transitionLabel(item.localization_transition)}
        </Transition>
      </td>
      <td>
        <Transition tone={falsePositiveTone(item.false_positive_transition, directional)}>
          {transitionLabel(item.false_positive_transition)}
        </Transition>
        <span className={s.sub}>
          {item.baseline?.false_positive_count ?? "?"} → {item.candidate?.false_positive_count ?? "?"}
        </span>
      </td>
      <td>
        <BugAttributionView item={item} />
      </td>
      <td>
        {item.evidence_differences.length ? (
          item.evidence_differences.map((difference) => difference.replaceAll("_", " ")).join(", ")
        ) : (
          <span className={s.sub}>No evidence-byte changes</span>
        )}
      </td>
      <td className={s.links}>
        {item.baseline ? <Link href={item.baseline_evidence_url}>Baseline</Link> : null}
        {item.candidate ? <Link href={item.candidate_evidence_url}>Candidate</Link> : null}
      </td>
    </tr>
  );
}

function Transition({ tone, children }: { tone: Tone; children: string }) {
  return (
    <span className={s.transition} data-tone={tone}>
      {children}
    </span>
  );
}

function CaseState({ state, side }: { state: CaseComparison["baseline"]; side: "baseline" | "candidate" }) {
  if (!state) return <span className={s.sub}>{side}: missing</span>;
  const validation = state.tests_passed === true ? "tests pass" : state.tests_passed === false ? "tests fail" : "tests n/a";
  const validators = state.validators_run.length ? state.validators_run.join(", ") : "no validators";
  const outcome = state.validation_eligible
    ? state.deterministic_pass === true
      ? "validated"
      : state.deterministic_pass === false
        ? "failed"
        : "not measured"
    : "outside validation denominator";
  return (
    <span className={s.sub}>
      {side}: {outcome} · {validation} · {validators} · patch{" "}
      {state.patch_applied ? "applied" : state.patch_provided ? "not applied" : "absent"} · score {state.score.toFixed(2)}
    </span>
  );
}

function FindingDelta({ item }: { item: CaseComparison }) {
  const baseline = new Map((item.baseline?.findings ?? []).map((finding) => [finding.finding_id, finding]));
  const candidate = new Map((item.candidate?.findings ?? []).map((finding) => [finding.finding_id, finding]));
  const added = Array.from(candidate.keys()).filter((id) => !baseline.has(id));
  const removed = Array.from(baseline.keys()).filter((id) => !candidate.has(id));
  const modified = Array.from(candidate.keys()).filter((id) => {
    const left = baseline.get(id);
    const right = candidate.get(id);
    return left && right && JSON.stringify(left) !== JSON.stringify(right);
  });
  if (!baseline.size && !candidate.size) return <span className={s.sub}>No findings recorded</span>;
  return (
    <details className={s.findings}>
      <summary>
        Findings {baseline.size} → {candidate.size} · +{added.length} / −{removed.length} / ~{modified.length}
      </summary>
      <ul>
        {added.slice(0, 6).map((id) => (
          <li key={`added-${id}`}>+ {candidate.get(id)?.title}</li>
        ))}
        {removed.slice(0, 6).map((id) => (
          <li key={`removed-${id}`}>− {baseline.get(id)?.title}</li>
        ))}
        {modified.slice(0, 6).map((id) => (
          <li key={`modified-${id}`}>~ {candidate.get(id)?.title}</li>
        ))}
      </ul>
    </details>
  );
}

function BugAttributionView({ item }: { item: CaseComparison }) {
  if (!item.bugs.length) return <span className={s.sub}>No per-bug detection attribution recorded</span>;
  return (
    <>
      {item.bugs.map((bug, index) => (
        <span className={s.sub} key={`${bug.bug_id}-${index}`}>
          <span className={s.bug}>{bug.bug_id}</span> · {bug.detection_state.replaceAll("_", " ")} · suite verdict: baseline{" "}
          {checkValue(bug.baseline_in_suite_validation)}, candidate {checkValue(bug.candidate_in_suite_validation)}
        </span>
      ))}
      <span className={s.sub}>Suite verdicts are case-level, not per-bug validation.</span>
    </>
  );
}

function transitionTone(
  transition: CaseComparison["transition"] | CaseComparison["detection_transition"],
  directional: boolean,
): Tone {
  if (directional && transition === "improved") return "success";
  if (directional && transition === "regressed") return "danger";
  if (transition === "unknown") return "warning";
  return "neutral";
}

function falsePositiveTone(transition: CaseComparison["false_positive_transition"], directional: boolean): Tone {
  if (directional && transition === "increased") return "danger";
  if (directional && transition === "decreased") return "success";
  if (transition === "unknown") return "warning";
  return "neutral";
}

function transitionLabel(transition: string) {
  return transition.replaceAll("_", " ");
}

function checkValue(value: boolean | null) {
  return value === null ? "?" : value ? "included" : "excluded";
}

function failureDelta(item: CaseComparison) {
  if (!item.resolved_failure_reasons.length && !item.new_failure_reasons.length) {
    return "No failure-reason change";
  }
  return [
    ...item.resolved_failure_reasons.map((reason) => `resolved: ${reason}`),
    ...item.new_failure_reasons.map((reason) => `new: ${reason}`),
  ].join(", ");
}
