import { Fragment, type CSSProperties, type ReactNode } from "react";

import type { MarkState } from "../../lib/trace";
import { Mark } from "../viz/Trace";
import s from "./EvaluationFlow.module.css";

/** Case counts at each step, summed over every reviewer and case in the recorded evidence. */
export type FlowCounts = {
  /** Case records in the evidence. Every one is sealed, whether it was repaired or stopped. */
  total: number;
  detected: number;
  withPatch: number;
  applied: number;
  /** Of the applied patches. */
  testsPassed: number;
  validatorsPassed: number;
  /** Applied, tests passed, and validators passed or were not required. */
  passedBoth: number;
  /** Cases the scorer marked as a pass. */
  repaired: number;
  /** Stopped: no patch, a patch that did not apply, a failed test or validator. */
  noPatch: number;
  notApplied: number;
  failedChecks: number;
};

/** A site mark on a paper ground, so a line never shows through a hollow square. */
function Node({ state, className = s.node }: { state: MarkState; className?: string }) {
  return (
    <span aria-hidden="true" className={className}>
      <Mark state={state} />
    </span>
  );
}

/** A recorded failure reason. It may wrap after an underscore, never inside a word. */
function Reason({ id }: { id: string }) {
  const parts = id.split("_");
  return (
    <code className={s.reason}>
      {parts.map((part, index) => (
        <Fragment key={index}>
          {part}
          {index < parts.length - 1 ? (
            <>
              _<wbr />
            </>
          ) : null}
        </Fragment>
      ))}
    </code>
  );
}

function Count({ value, children, mark }: { value: number; children: ReactNode; mark?: MarkState }) {
  return (
    <span className={s.out}>
      {mark ? <Node className={s.swatch} state={mark} /> : null}
      <b>{value}</b> {children}
    </span>
  );
}

function Enters({ children }: { children: ReactNode }) {
  return (
    <p className={s.enters}>
      <span className={s.key}>input</span> {children}
    </p>
  );
}

/** `--i` is the column on the wide track, `--n` the row on the narrow one. */
const at = (column: number, row: number) => ({ "--i": column, "--n": row }) as CSSProperties;

/**
 * The evaluation flow as a two-lane track. The upper lane is the repair path; the
 * lower lane carries stopped cases, which rejoin at the evidence seal because they
 * are sealed and counted too. The list is the content; every connector is drawn in
 * CSS and hidden from assistive technology.
 */
export function EvaluationFlow({ counts, source }: { counts: FlowCounts; source: string }) {
  const stopped = counts.noPatch + counts.notApplied + counts.failedChecks;
  // Purple means repaired. The rejoin node only earns it when every case that passed
  // both checks is also a scorer pass.
  const repairedAtJoin = counts.passedBoth === counts.repaired;

  return (
    <figure className={s.figure} data-reveal="fade">
      <div className={s.stage}>
        <div aria-hidden="true" className={s.lines}>
          <span className={s.laneLabel} data-lane="enters">
            input
          </span>
          <span className={s.laneLabel} data-lane="stopped">
            stopped
          </span>
          <span className={s.repair}>
            <span className={s.trackIn} />
            <span className={s.fork} />
            <span className={s.trackOut} />
          </span>
          <span className={s.lane} />
        </div>

        {/* role="list": Safari drops list semantics when list-style is none. */}
        <ol className={s.steps} role="list">
          <li className={s.step} data-step="reviewer" style={at(0, 0)}>
            <Node state="pass" />
            <div className={s.head}>
              <span className={s.name}>Reviewer output</span>{" "}
              <span className={s.outs}>
                <Count value={counts.detected}>detected</Count>
              </span>
            </div>
            <Enters>diff + files</Enters>
            <p className={s.never}>No case stops here.</p>
          </li>

          <li className={s.step} data-step="patch" style={at(1, 1)}>
            <Node state="pass" />
            <div className={s.head}>
              <span className={s.name}>Suggested patch</span>{" "}
              <span className={s.outs}>
                <Count value={counts.withPatch}>with patch</Count>
              </span>
            </div>
            <Enters>unified diff</Enters>
            <p className={`${s.stop} ${s.stub}`}>
              <Node className={s.exit} state="fail" />
              <b>{counts.noPatch}</b> <span className={s.why}>stop if no patch</span> <Reason id="patch_required_but_missing" />
            </p>
          </li>

          <li className={s.step} data-step="workspace" style={at(2, 2)}>
            <Node state="pass" />
            <div className={s.head}>
              <span className={s.name}>Isolated workspace</span>{" "}
              <span className={s.outs}>
                <Count value={counts.applied}>applied</Count>
              </span>
            </div>
            <Enters>pinned snapshot</Enters>
            <p className={`${s.stop} ${s.stub}`}>
              <Node className={s.exit} state="fail" />
              <b>{counts.notApplied}</b> <span className={s.why}>stop if the patch does not apply</span>{" "}
              <Reason id="patch_apply_failed" />
            </p>
          </li>

          <li className={s.step} data-step="tests" style={at(3, 3)}>
            <Node state="pass" />
            <div className={s.head}>
              <span className={s.name}>Tests</span>{" "}
              <span className={s.outs}>
                <Count value={counts.testsPassed}>pass</Count>
              </span>
            </div>
            <p className={s.never}>Runs in parallel with validators.</p>
            <Enters>test command</Enters>
            <p className={s.stop}>
              <span className={s.why}>stops if tests fail</span> <Reason id="tests_failed" />
            </p>
          </li>

          <li className={s.step} data-step="validators" style={at(3, 4)}>
            <span aria-hidden="true" className={s.branch} />
            <Node state="pass" />
            <div className={s.head}>
              <span className={s.name}>Validators</span>{" "}
              <span className={s.outs}>
                <Count value={counts.validatorsPassed}>pass</Count>
              </span>
            </div>
            <p className={s.never}>Runs in parallel with tests.</p>
            <Enters>validator rules</Enters>
            <p className={s.stop}>
              <span className={s.why}>stops if a validator fails</span> <Reason id="structural_validation_failed" />
            </p>
            <p className={s.join}>
              <Node state={repairedAtJoin ? "repaired" : "pass"} />
              <span className={s.why}>{repairedAtJoin ? "pass both" : "tests and validators"}</span>{" "}
              <Count value={counts.passedBoth}>{repairedAtJoin ? "repaired" : "pass both"}</Count>
            </p>
            <p className={`${s.joinStop} ${s.stub}`}>
              <Node className={s.exit} state="fail" />
              <b>{counts.failedChecks}</b> <span className={s.why}>stop if either fails</span>
            </p>
          </li>

          <li className={s.step} data-step="seal" style={at(5, 5)}>
            <Node state="pass" />
            <div className={s.head}>
              <span className={s.name}>Evidence bundle</span>{" "}
              <span className={s.outs}>
                <Count value={counts.total}>recorded</Count>
              </span>
            </div>
            <Enters>hashes</Enters>
            <p className={s.never}>No case stops here.</p>
            <p className={`${s.rejoin} ${s.stub}`}>
              <span className={s.rejoinText}>
                <b>{stopped}</b>{" "}
                <span>
                  stopped<span className={s.why}>, recorded too</span>
                </span>
              </span>
            </p>
          </li>

          <li className={s.step} data-step="metrics" style={at(6, 6)}>
            <Node state="pass" />
            <div className={s.head}>
              <span className={s.name}>Metrics</span>{" "}
              <span className={s.outs}>
                <Count mark="pass" value={counts.detected}>
                  detected
                </Count>{" "}
                <Count mark="repaired" value={counts.repaired}>
                  repaired
                </Count>
              </span>
            </div>
            <Enters>recorded results</Enters>
            <p className={s.never}>No case stops here.</p>
          </li>
        </ol>
      </div>
      <figcaption className={s.caption}>{source}</figcaption>
    </figure>
  );
}
