import Link from "next/link";

import { evidence, evidenceSummary } from "../../lib/homeEvidence";
import { SectionHead } from "./SectionHead";
import s from "./ContactSheet.module.css";

type Mark = "fixed" | "found" | "missed";

/** Reviewers listed before the sheet points to the leaderboard for the rest. */
const ROW_CAP = 10;

const LABEL: Record<Mark, string> = {
  fixed: "detected and repaired",
  found: "detected, not repaired",
  missed: "missed",
};

/**
 * Every recorded verdict for the pack in one table: a row per reviewer, a column
 * per case. Hollow square: detected, not repaired. Filled square: detected and repaired.
 */
export function ContactSheet({ caseTotal, packCount }: { caseTotal: number; packCount: number }) {
  const { reviewerCount, findAll, repairAll } = evidenceSummary;
  const cases = evidence.pack.cases;
  const reviewers = evidence.reviewers.slice(0, ROW_CAP);

  const stats = [
    { figure: `${findAll}/${reviewerCount}`, label: `reviewers detect every seeded bug in ${evidence.pack.id}` },
    { figure: `${repairAll}/${reviewerCount}`, label: "return a patch that passes every gate" },
    { figure: String(caseTotal), label: `authored cases across ${packCount} packs` },
  ];

  return (
    <section aria-labelledby="sheet-title" className={`ui-band ${s.root}`} data-nav-theme="dark" data-theme="dark">
      <div className="ui-container">
        <SectionHead eyebrow="Case by case" id="sheet-title" index="04" title={`All ${cases.length} cases`}>
          <p>
            One row per reviewer and one column per case. A hollow square means the bug was detected,
            and a filled square means the patch also passed the tests and validators.
          </p>
        </SectionHead>

        <div className={s.sheet} data-reveal="">
          <div className={s.scroll}>
            <table className={s.table} style={{ "--cases": cases.length } as React.CSSProperties}>
              <caption className="ui-visually-hidden">
                Outcome of each reviewer on each case in {evidence.pack.id}
              </caption>
              <thead>
                <tr>
                  <th scope="col">Reviewer</th>
                  {cases.map((item, index) => (
                    <th key={item.id} scope="col">
                      <Link href={`/cases/${item.id}?benchmark_set=${evidence.pack.id}`} title={item.title}>
                        {String(index + 1).padStart(2, "0")}
                        <span className="ui-visually-hidden">: {item.title}</span>
                      </Link>
                    </th>
                  ))}
                  <th scope="col">Detected</th>
                  <th scope="col">Repaired</th>
                </tr>
              </thead>
              <tbody>
                {reviewers.map((reviewer, row) => (
                  <tr key={reviewer.id}>
                    <th scope="row">{reviewer.id}</th>
                    {reviewer.cases.map((result, column) => {
                      const mark: Mark = result.pass ? "fixed" : result.detected ? "found" : "missed";
                      return (
                        <td key={result.case_id}>
                          <i
                            data-mark={mark}
                            style={{ "--n": row * cases.length + column } as React.CSSProperties}
                            title={`${cases[column]?.title ?? result.case_id}: ${LABEL[mark]}`}
                          />
                          <span className="ui-visually-hidden">{LABEL[mark]}</span>
                        </td>
                      );
                    })}
                    <td className={s.count} data-label="detected">
                      {reviewer.metrics.bugs_found}/{reviewer.metrics.case_count}
                    </td>
                    <td className={s.count} data-fixed={reviewer.metrics.validated_passes > 0 ? "" : undefined} data-label="repaired">
                      {reviewer.metrics.validated_passes}/{reviewer.metrics.case_count}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <ul className={s.legend}>
            <li>
              <i data-mark="found" /> Detected, not repaired
            </li>
            <li>
              <i data-mark="fixed" /> Detected and repaired
            </li>
            <li>
              <i data-mark="missed" /> Missed
            </li>
            <li className={s.legendNote}>
              {evidence.reviewers.length > reviewers.length ? (
                <Link href="/leaderboard">
                  {reviewers.length} of {evidence.reviewers.length} reviewers shown. See all on the leaderboard
                </Link>
              ) : (
                "Every reviewer here is a built-in control, not a model or a product."
              )}
            </li>
          </ul>
        </div>

        <dl className={s.stats}>
          {stats.map((stat, index) => (
            <div data-delay={index * 110} data-reveal="" key={stat.label}>
              <dt>{stat.label}</dt>
              <dd>{stat.figure}</dd>
            </div>
          ))}
        </dl>
      </div>
    </section>
  );
}
