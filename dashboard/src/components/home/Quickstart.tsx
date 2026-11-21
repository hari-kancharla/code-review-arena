import Link from "next/link";

import { QUICKSTART_STEPS } from "../../data/cliTranscripts";
import { CopyButton } from "./CopyButton";
import { SectionHead } from "./SectionHead";
import s from "./Quickstart.module.css";

const OUTCOMES = [
  {
    tone: "pass",
    name: "Repair passed",
    text: "The patch applied, the case's tests passed and the validators passed.",
  },
  {
    tone: "fail",
    name: "Repair failed",
    text: "The patch did not apply, or the tests or validators failed. The reviewer may still have detected the bug.",
  },
  {
    tone: "skip",
    name: "Not measured",
    text: "There is no execution-backed evidence for the case, so no result is reported.",
  },
];

export function Quickstart() {
  return (
    <section aria-labelledby="quickstart-title" className={`ui-band ${s.root}`} data-nav-theme="dark" data-theme="dark">
      <div className="ui-container">
        <SectionHead eyebrow="Quickstart" id="quickstart-title" index="05" title="Run it locally">
          <p>
            The built-in reviewers are deterministic and need no API key. To score a model, wrap it
            with the custom-command reviewer.
          </p>
        </SectionHead>

        <div className={s.grid}>
          <ol className={s.steps}>
            {QUICKSTART_STEPS.map((step, index) => (
              <li data-delay={index * 90} data-reveal="" key={step.title}>
                <div className={s.stepHead}>
                  <span className={s.stepIndex}>{String(index + 1).padStart(2, "0")}</span>
                  <h3>{step.title}</h3>
                  <p>{step.note}</p>
                </div>
                <div className={s.command}>
                  <pre>
                    <span aria-hidden="true">$ </span>
                    {step.command}
                  </pre>
                  <CopyButton className={s.copy} value={step.command} />
                </div>
                {step.output.length ? (
                  <pre className={s.output}>
                    {step.output.map((line, i) => (
                      <span data-tone={line.tone ?? "out"} key={i}>
                        {line.text}
                        {"\n"}
                      </span>
                    ))}
                  </pre>
                ) : null}
              </li>
            ))}
          </ol>

          <aside className={s.aside}>
            <p className="ui-label">Possible outcomes</p>
            <ul className={s.outcomes} data-stagger="">
              {OUTCOMES.map((outcome) => (
                <li data-tone={outcome.tone} key={outcome.name}>
                  <i aria-hidden="true" />
                  <h3>{outcome.name}</h3>
                  <p>{outcome.text}</p>
                </li>
              ))}
            </ul>
            <div className={s.asideLinks}>
              <Link className="ui-btn" href="/docs/getting-started">
                Getting started <span className="ui-arrow">→</span>
              </Link>
              <Link className="ui-link" href="/docs/custom-command-reviewer">
                Custom-command reviewer <span className="ui-arrow">→</span>
              </Link>
            </div>
          </aside>
        </div>
      </div>
    </section>
  );
}
