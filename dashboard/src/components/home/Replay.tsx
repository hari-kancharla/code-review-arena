"use client";

import { useState } from "react";

import type { HomeEvidence, ReviewerEvidence, StageResult } from "../../lib/homeEvidence";
import { DiffView } from "./DiffView";
import s from "./Replay.module.css";

type Tone = "pass" | "fail" | "skip";
type Step = { key: string; label: string; tone: Tone; note: string };

function steps(result: StageResult, reviewer: ReviewerEvidence): Step[] {
  const tone = (ran: boolean, ok: boolean | null): Tone => (!ran ? "skip" : ok ? "pass" : "fail");
  return [
    { key: "found", label: "Detected", tone: result.detected ? "pass" : "fail", note: result.detected ? "bug detected" : "missed" },
    {
      key: "located",
      label: "Localized",
      tone: result.localized ? "pass" : "fail",
      note: result.localized ? "right lines" : reviewer.featured.line_match === "same_file" ? "right file, wrong lines" : "wrong place",
    },
    {
      key: "patch",
      label: "Patch",
      tone: result.patch_provided ? "pass" : "fail",
      note: result.patch_provided ? "proposed" : "none proposed",
    },
    {
      key: "applied",
      label: "Applied",
      tone: tone(result.patch_provided, result.patch_applied),
      note: !result.patch_provided ? "skipped" : result.patch_applied ? "applied cleanly" : "did not apply",
    },
    {
      key: "tests",
      label: "Tests",
      tone: tone(result.tests_ran, result.tests_passed),
      note: !result.tests_ran ? "not run" : result.tests_passed ? "passed" : "failed",
    },
    {
      key: "validators",
      label: "Validators",
      tone: tone(result.validators_ran, result.validators_passed),
      note: !result.validators_ran ? "not run" : result.validators_passed ? "passed" : "failed",
    },
  ];
}

const VIEWS = [
  { id: "patch", label: "Patch" },
  { id: "tests", label: "Tests" },
  { id: "finding", label: "Finding" },
] as const;
type View = (typeof VIEWS)[number]["id"];

/** Mark for one cell of the ten-case grid. */
const cellTone = (ran: boolean, ok: boolean | null): Tone => (!ran ? "skip" : ok ? "pass" : "fail");

export function Replay({
  reviewers,
  featured,
  cases,
  roles,
}: {
  reviewers: ReviewerEvidence[];
  featured: HomeEvidence["featured_case"];
  cases: HomeEvidence["pack"]["cases"];
  roles: Record<string, string>;
}) {
  // Open on the first reviewer that finds the bug but does not repair it.
  const initial = Math.max(0, reviewers.findIndex((r) => r.metrics.validated_passes === 0));
  const [index, setIndex] = useState(initial);
  const [view, setView] = useState<View>("patch");
  const reviewer = reviewers[index];
  const result = reviewer.cases.find((c) => c.case_id === featured.id) ?? reviewer.cases[0];
  const rail = steps(result, reviewer);
  const repaired = result.pass;
  const finding = reviewer.featured.finding;

  const onListKey = (event: React.KeyboardEvent<HTMLDivElement>) => {
    const delta = event.key === "ArrowDown" || event.key === "ArrowRight" ? 1 : event.key === "ArrowUp" || event.key === "ArrowLeft" ? -1 : 0;
    if (!delta) return;
    event.preventDefault();
    const next = (index + delta + reviewers.length) % reviewers.length;
    setIndex(next);
    event.currentTarget.querySelectorAll<HTMLButtonElement>("[role=radio]")[next]?.focus();
  };
  const onTabKey = (event: React.KeyboardEvent<HTMLDivElement>) => {
    const delta = event.key === "ArrowRight" ? 1 : event.key === "ArrowLeft" ? -1 : 0;
    if (!delta) return;
    event.preventDefault();
    const at = VIEWS.findIndex((v) => v.id === view);
    const next = VIEWS[(at + delta + VIEWS.length) % VIEWS.length];
    setView(next.id);
    event.currentTarget.querySelector<HTMLButtonElement>(`[data-view="${next.id}"]`)?.focus();
  };

  return (
    <div className={s.root}>
      <div aria-label="Reviewer" className={s.list} onKeyDown={onListKey} role="radiogroup">
        {reviewers.map((item, i) => {
          const m = item.metrics;
          return (
            <button
              aria-checked={i === index}
              className={s.reviewer}
              key={item.id}
              onClick={() => setIndex(i)}
              role="radio"
              tabIndex={i === index ? 0 : -1}
              type="button"
            >
              <span className={s.reviewerName}>{item.id}</span>
              <span className={s.reviewerRole}>{roles[item.id] ?? "Built-in control."}</span>
              <span className={s.meters}>
                <span>
                  <i style={{ transform: `scaleX(${m.bugs_found / m.case_count})` }} />
                  <em>
                    {m.bugs_found}/{m.case_count} detected
                  </em>
                </span>
                <span data-kind="repair">
                  <i style={{ transform: `scaleX(${m.validated_passes / m.case_count})` }} />
                  <em>
                    {m.validated_passes}/{m.case_count} repaired
                  </em>
                </span>
              </span>
            </button>
          );
        })}
      </div>

      <div aria-live="polite" className={s.stage} data-theme="dark">
        <header className={s.stageHead}>
          <div>
            <p className="ui-label">{featured.id}</p>
            <h3>{featured.title}</h3>
          </div>
          <p className={s.stamp} data-tone={repaired ? "pass" : "fail"} key={`stamp-${reviewer.id}`}>
            {repaired ? "Repair passed" : "Repair failed"}
          </p>
        </header>

        {/* Re-keyed per reviewer so the gates resolve one after another each time. */}
        <ol className={s.rail} key={`rail-${reviewer.id}`}>
          {rail.map((step, i) => (
            <li data-tone={step.tone} key={step.key} style={{ "--i": i } as React.CSSProperties}>
              <i aria-hidden="true" />
              <b>{step.label}</b>
              <span>{step.note}</span>
            </li>
          ))}
        </ol>

        <div aria-label="Evidence" className={s.tabs} onKeyDown={onTabKey} role="tablist">
          {VIEWS.map((item) => (
            <button
              aria-controls="replay-panel"
              aria-selected={view === item.id}
              data-view={item.id}
              id={`replay-tab-${item.id}`}
              key={item.id}
              onClick={() => setView(item.id)}
              role="tab"
              tabIndex={view === item.id ? 0 : -1}
              type="button"
            >
              {item.label}
            </button>
          ))}
          <span className={s.runId}>run {reviewer.run_id}</span>
        </div>

        <div
          aria-labelledby={`replay-tab-${view}`}
          className={s.panel}
          id="replay-panel"
          key={`${reviewer.id}-${view}`}
          role="tabpanel"
          tabIndex={0}
        >
          {view === "patch" ? (
            reviewer.featured.patch.trim().startsWith("---") ? (
              <DiffView diff={reviewer.featured.patch} />
            ) : (
              <pre className={s.raw}>
                {reviewer.featured.patch.trim() || "No patch was proposed."}
                {reviewer.featured.patch_error ? `\n\n# ${reviewer.featured.patch_error}` : ""}
              </pre>
            )
          ) : null}
          {view === "tests" ? (
            <pre className={s.raw}>
              {reviewer.featured.test_tail || `Tests did not run: ${result.failure_reasons[0]?.replace(/_/g, " ") ?? "no patch to test"}.`}
            </pre>
          ) : null}
          {view === "finding" ? (
            finding ? (
              <dl className={s.kv}>
                <div>
                  <dt>title</dt>
                  <dd>{finding.title}</dd>
                </div>
                <div>
                  <dt>where</dt>
                  <dd>
                    {finding.file}:{finding.line_start}-{finding.line_end}
                  </dd>
                </div>
                <div>
                  <dt>suggested_fix</dt>
                  <dd>{finding.suggested_fix}</dd>
                </div>
                <div>
                  <dt>scored as</dt>
                  <dd>{reviewer.featured.evidence_status?.replace(/_/g, " ") ?? "unscored"}</dd>
                </div>
              </dl>
            ) : (
              <pre className={s.raw}>No finding returned.</pre>
            )
          ) : null}
        </div>

        <footer className={s.matrix}>
          <p className="ui-label">
            All {cases.length} cases · {reviewer.id}
          </p>
          <div className={s.matrixGrid} key={`grid-${reviewer.id}`} role="img" aria-label={`${reviewer.metrics.bugs_found} of ${cases.length} bugs detected, ${reviewer.metrics.validated_passes} of ${cases.length} repaired.`}>
            {(["detected", "applied", "tests", "repaired"] as const).map((row) => (
              <div className={s.matrixRow} key={row}>
                <span>{row}</span>
                {reviewer.cases.map((c, i) => {
                  const tone: Tone =
                    row === "detected"
                      ? c.detected
                        ? "pass"
                        : "fail"
                      : row === "applied"
                        ? cellTone(c.patch_provided, c.patch_applied)
                        : row === "tests"
                          ? cellTone(c.tests_ran, c.tests_passed)
                          : c.pass
                            ? "pass"
                            : "fail";
                  const title = cases.find((item) => item.id === c.case_id)?.title ?? c.case_id;
                  return <i data-tone={tone} key={c.case_id} style={{ "--i": i } as React.CSSProperties} title={`${title}: ${row} ${tone}`} />;
                })}
              </div>
            ))}
          </div>
        </footer>
      </div>
    </div>
  );
}
