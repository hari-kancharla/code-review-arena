import { Mark, TraceLegend } from "../viz/Trace";
import { withBreaks } from "./breaks";
import s from "./casetrace.module.css";
import type { StageModel, StageView } from "./stages";

const line = (traveled: boolean) => (traveled ? "run" : "skip");

/**
 * The page's figure: the six stages of one case as marks on a rail. Tests and
 * validators both run once the patch applies, so the rail forks after Applied and
 * joins again before Repaired. A solid segment was traveled; a dashed one was not
 * reached. Each stage prints one fact from the record and links to its evidence.
 *
 * The list is its own text equivalent: every item reads its stage, its state in
 * words and its fact.
 */
export function StageRail({ model }: { model: StageModel }) {
  const { flow } = model;
  // "side" is the other gate's segment that passes a gate's own row on narrow screens.
  const segments: Record<StageView["name"], { before?: string; after?: string; side?: string }> = {
    Detected: { after: line(!model.error) },
    Patch: { after: line(flow.toApplied) },
    Applied: { after: line(flow.toGates) },
    Tests: { before: line(flow.toTests), after: line(flow.fromTests), side: line(flow.toValidators) },
    Validators: { before: line(flow.toValidators), after: line(flow.fromValidators), side: line(flow.fromTests) },
    Repaired: { before: line(flow.toRepaired) },
  };
  // A stage links to its evidence tab; Repaired links to the reasons when the engine recorded any.
  const href = (stage: StageView) =>
    stage.tab ? `#evidence-${stage.tab}` : stage.name === "Repaired" && model.reasons ? "#failure-reasons" : null;
  return (
    <section aria-labelledby="stages-title" className={`${s.root} ${s.figure}`}>
      <h2 className="ui-visually-hidden" id="stages-title">
        Stages
      </h2>
      <p className="ui-visually-hidden">
        Six stages in order. Tests and validators both run after the patch applies. Outcome: {model.outcome.text}.
      </p>
      <ol className={s.rail}>
        {model.stages.map((stage) => (
          <li
            className={s.node}
            data-after={segments[stage.name].after}
            data-before={segments[stage.name].before}
            data-side={segments[stage.name].side}
            data-stage={stage.name}
            key={stage.name}
          >
            <Mark state={stage.state} />
            <span className={s.stageName}>{href(stage) ? <a href={href(stage)!}>{stage.name}</a> : stage.name}</span>
            <span className="ui-visually-hidden">: {stage.word}. </span>
            <span className={s.fact}>{withBreaks(stage.fact)}</span>
            {stage.detail ? (
              <>
                <span className="ui-visually-hidden">. </span>
                <span className={s.detail}>{withBreaks(stage.detail)}</span>
              </>
            ) : null}
          </li>
        ))}
      </ol>
      <div className={s.legend}>
        <TraceLegend withInterval={false} />
        <p>
          <i aria-hidden="true" className={s.legendSkip} />
          not reached
        </p>
        {model.error ? (
          <p>
            <Mark state="unknown" />
            not recorded
          </p>
        ) : null}
      </div>
    </section>
  );
}
