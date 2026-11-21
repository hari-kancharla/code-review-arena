import Link from "next/link";

import { CaseId } from "../../../components/cases/CaseId";
import { CodeFrame, CommandLine } from "../../../components/cases/CodeFrame";
import { SeverityMark } from "../../../components/cases/SeverityMark";
import { SectionIndex } from "../../../components/chrome/SectionIndex";
import { DiffView } from "../../../components/home/DiffView";
import { Mark } from "../../../components/viz/Trace";
import { diffRows } from "../../../lib/homeEvidence";
import s from "./case.module.css";

import { fetchRecord } from "../../../lib/apiPage";
import { safeDecode } from "../../../lib/dates";
type CaseDetail = {
  id: string;
  title: string;
  description: string;
  category: string;
  severity: string;
  stack: string[];
  benchmark_set: "v1" | "audit_v1" | "audit_v2";
  input?: { diff?: string };
  diff: string;
  reference_patch: string | null;
  validation: {
    patch_required: boolean;
    tests_required: boolean;
    structural_validators: string[];
    max_false_positives: number;
  };
  execution: {
    run_tests: boolean;
    test_command: string | string[] | null;
    timeout_seconds: number;
    docker_image: string | null;
  };
  ground_truth: {
    primary_bug: {
      summary: string;
      concepts: string[];
      files: Array<{ path: string; line_ranges: Array<{ start: number; end: number }> }>;
      acceptable_fix_keywords: string[];
    };
  };
};

export async function generateMetadata({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return { title: `Case ${safeDecode(id)}` };
}

const SECTIONS = [
  { id: "diff", label: "Pull request diff" },
  { id: "bug", label: "Seeded bug" },
  { id: "validation", label: "Validation" },
  { id: "reference-patch", label: "Reference patch" },
];

/** Lines a diff takes once rendered. */
const lineCount = (diff: string) => (diff.trim() ? diffRows(diff).length : 0);

function YesNo({ value }: { value: boolean }) {
  return (
    <span className={s.flag}>
      <Mark state={value ? "pass" : "none"} />
      {value ? "yes" : "no"}
    </span>
  );
}

export default async function CasePage({
  params,
  searchParams,
}: {
  params: Promise<{ id: string }>;
  searchParams: Promise<{ benchmark_set?: string }>;
}) {
  const { id } = await params;
  const query = await searchParams;
  const requested = query.benchmark_set;
  const benchmarkSet =
    requested === "audit_v1" || requested === "audit_v2" ? requested : "v1";
  const item = await fetchRecord<CaseDetail>(`/cases/${id}?benchmark_set=${benchmarkSet}`);
  const bug = item.ground_truth.primary_bug;
  const validators = item.validation.structural_validators;
  const command = item.execution.test_command;
  const diffName = item.input?.diff ?? "pr.diff";
  return (
    <div className={s.root}>
      <header className={s.head}>
        <p className={s.crumb}>
          <Link className={s.link} href="/cases">
            Cases
          </Link>{" "}
          /{" "}
          <Link className={s.link} href={`/cases?pack=${item.benchmark_set}`}>
            {item.benchmark_set}
          </Link>
        </p>
        <h1 className={s.title}>{item.title}</h1>
        <p className={s.lead}>{item.description.trim()}</p>
        <dl className={s.facts}>
          <div className={s.factWide}>
            <dt>Case</dt>
            <dd>
              <CaseId id={item.id} />
            </dd>
          </div>
          <div>
            <dt>Pack</dt>
            <dd>{item.benchmark_set}</dd>
          </div>
          <div>
            <dt>Category</dt>
            <dd>{item.category}</dd>
          </div>
          <div>
            <dt>Severity</dt>
            <dd className={s.severity}>
              <SeverityMark severity={item.severity} />
              {item.severity}
            </dd>
          </div>
          <div className={s.factWide}>
            <dt>Stack</dt>
            <dd>{item.stack.join(" · ")}</dd>
          </div>
        </dl>
      </header>

      <div className={s.reading}>
        <aside className={s.aside}>
          <SectionIndex items={SECTIONS} />
        </aside>
        <div className={s.sections}>
          <section aria-labelledby="diff-title" className={s.section} id="diff">
            <h2 className={s.sectionTitle} id="diff-title">
              Pull request diff
            </h2>
            <CodeFrame lines={lineCount(item.diff)} name={diffName} text={item.diff} what="diff">
              <DiffView diff={item.diff} empty="No diff recorded." />
            </CodeFrame>
          </section>

          <section aria-labelledby="bug-title" className={s.section} id="bug">
            <h2 className={s.sectionTitle} id="bug-title">
              Seeded bug
            </h2>
            <dl className={s.rows}>
              <div>
                <dt>Summary</dt>
                <dd>{bug.summary.trim()}</dd>
              </div>
              <div>
                <dt>Files</dt>
                <dd>
                  <ul className={s.plain}>
                    {bug.files.map((file) => (
                      <li className={s.mono} key={file.path}>
                        {file.path}:{file.line_ranges.map((range) => `${range.start}-${range.end}`).join(", ")}
                      </li>
                    ))}
                  </ul>
                </dd>
              </div>
              <div>
                <dt>Concepts</dt>
                <dd className={s.mono}>{bug.concepts.join(" · ")}</dd>
              </div>
            </dl>
          </section>

          <section aria-labelledby="validation-title" className={s.section} id="validation">
            <h2 className={s.sectionTitle} id="validation-title">
              Validation
            </h2>
            <dl className={s.rows}>
              <div>
                <dt>Patch required</dt>
                <dd>
                  <YesNo value={item.validation.patch_required} />
                </dd>
              </div>
              <div>
                <dt>Tests required</dt>
                <dd>
                  <YesNo value={item.validation.tests_required} />
                </dd>
              </div>
              <div>
                <dt>Allowed false positives</dt>
                <dd className={s.mono}>{item.validation.max_false_positives}</dd>
              </div>
              <div>
                <dt>Test command</dt>
                <dd>
                  {command == null ? (
                    <span className={s.mono}>not configured</span>
                  ) : (
                    <CommandLine command={Array.isArray(command) ? command.join(" ") : command} />
                  )}
                </dd>
              </div>
              <div>
                <dt>Timeout</dt>
                <dd className={s.mono}>{item.execution.timeout_seconds}s</dd>
              </div>
              <div>
                <dt>Structural validators</dt>
                <dd>
                  {validators.length ? (
                    <ul className={s.plain}>
                      {validators.map((validator) => (
                        <li className={s.mono} key={validator}>
                          {validator}
                        </li>
                      ))}
                    </ul>
                  ) : (
                    "No structural validator configured; execution evidence may still apply."
                  )}
                </dd>
              </div>
            </dl>
          </section>

          <section aria-labelledby="reference-patch-title" className={s.section} id="reference-patch">
            <h2 className={s.sectionTitle} id="reference-patch-title">
              Reference patch
            </h2>
            {item.reference_patch ? (
              <CodeFrame lines={lineCount(item.reference_patch)} name="reference.patch" text={item.reference_patch} what="patch">
                <DiffView diff={item.reference_patch} />
              </CodeFrame>
            ) : (
              <p className={s.none}>This case has no reference patch.</p>
            )}
          </section>
        </div>
      </div>
    </div>
  );
}
