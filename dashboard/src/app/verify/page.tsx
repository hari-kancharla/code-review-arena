import fs from "fs";
import { stamp } from "../../lib/dates";
import Link from "next/link";
import path from "path";

import { PageHeader } from "../../components/PageHeader";
import { Capped } from "../../components/forms/Capped";
import { CommandFrame, CommandLine } from "../../components/forms/Command";
import f from "../../components/forms/forms.module.css";
import { Mark } from "../../components/viz/Trace";
import { EXPECTED_REPORT_SCHEMA_VERSION } from "../../lib/auditReport";
import type { MarkState } from "../../lib/trace";
import s from "./verify.module.css";


export const metadata = { title: "Verify" };
type Check = {
  status: "passing" | "failing" | "unknown";
  checked_at: string | null;
  command: string;
  explanation: string;
};
type Baseline = {
  status: Check["status"];
  checked_at: string | null;
  command: string;
  meaning: string;
  run_id: string | null;
  metrics: null | {
    detection_f_beta: number | null;
    validated_f_beta: number | null;
    validated_case_rate: number | null;
    deterministic_passes: number | null;
    validated_eligible_case_count?: number | null;
    case_count: number;
  };
};
type Snapshot = {
  schema_version: string;
  project_name: string;
  generated_at: string;
  benchmark_sets: Record<string, Check>;
  quality_checks: Record<string, Check>;
  capabilities: Record<string, Check>;
  baselines: Record<string, Baseline>;
};

const reproduce = `python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"
arena validate benchmark_sets/audit_v1
arena run benchmark_sets/audit_v1 --reviewer reference-patch --mode full --allow-local-execution
arena run benchmark_sets/audit_v1 --reviewer control:keyword_gamer --mode full --allow-local-execution
arena leaderboard runs/ --metric validated_case_rate --beta 1.0 --include-unverified`;

const generate =
  "python scripts/generate_verification_snapshot.py --run-validation --run-quality-checks --generate-report";

/** Controls listed before "Show all". */
const CONTROL_CAP = 8;
/** Case units drawn per control. Longer packs print the count only. */
const UNIT_MAX = 24;

const STATUS: Record<Check["status"], { mark: MarkState; word: string }> = {
  passing: { mark: "pass", word: "passing" },
  failing: { mark: "fail", word: "failing" },
  unknown: { mark: "unknown", word: "not recorded" },
};

function loadSnapshot(): { snapshot: Snapshot | null; error: string | null } {
  const file = path.join(process.cwd(), "public", "verification.json");
  if (!fs.existsSync(file)) return { snapshot: null, error: null };
  let parsed: unknown;
  try {
    parsed = JSON.parse(fs.readFileSync(file, "utf-8"));
  } catch (cause) {
    const detail = cause instanceof Error ? cause.message : String(cause);
    return {
      snapshot: null,
      error: `verification.json is not valid JSON (${detail}). Regenerate it with scripts/generate_verification_snapshot.py.`,
    };
  }
  const version = (parsed as { schema_version?: unknown }).schema_version;
  if (version !== EXPECTED_REPORT_SCHEMA_VERSION) {
    return {
      snapshot: null,
      error:
        `verification.json schema_version ${JSON.stringify(version)} does not match the ` +
        `expected ${JSON.stringify(EXPECTED_REPORT_SCHEMA_VERSION)}. ` +
        `Regenerate it with scripts/generate_verification_snapshot.py.`,
    };
  }
  return { snapshot: parsed as Snapshot, error: null };
}

type Entry = { label: string; check: Check };
type Group = { name: string; entries: Entry[] };

/** A check the snapshot has no entry for reads as not recorded. */
const entry = (label: string, check: Check | undefined): Entry => ({
  label,
  check: check ?? {
    status: "unknown",
    checked_at: null,
    command: "",
    explanation: "This snapshot has no entry for this check.",
  },
});

/** The checks in the snapshot's own groups, in the order they are run. */
function checkGroups(snapshot: Snapshot): Group[] {
  return [
    {
      name: "Quality checks",
      entries: [
        entry("Backend tests", snapshot.quality_checks?.tests),
        entry("Lint", snapshot.quality_checks?.lint),
        entry("Typecheck", snapshot.quality_checks?.typecheck),
        entry("Dashboard build", snapshot.quality_checks?.dashboard_build),
      ],
    },
    {
      name: "Pack validation",
      entries: [entry("audit_v1 validation", snapshot.benchmark_sets?.audit_v1)],
    },
    {
      name: "Control baselines",
      entries: [
        { label: "reference-patch baseline", check: baselineCheck(snapshot.baselines?.["reference-patch"]) },
        {
          label: "control:keyword_gamer baseline (adversarial)",
          check: baselineCheck(snapshot.baselines?.["control:keyword_gamer"]),
        },
      ],
    },
    {
      name: "Capabilities",
      entries: [
        entry("Audit report generation", snapshot.capabilities?.audit_report_generation),
        entry("Custom-command reviewer", snapshot.capabilities?.custom_command_reviewer),
      ],
    },
  ];
}

export default function VerifyPage() {
  const { snapshot, error } = loadSnapshot();
  const groups = snapshot ? checkGroups(snapshot) : [];
  const checks = groups.flatMap((group) => group.entries.map((item) => item.check));
  const passing = checks.filter((check) => check.status === "passing").length;
  const failing = checks.filter((check) => check.status === "failing").length;
  const unknown = checks.length - passing - failing;
  const controls = snapshot ? Object.entries(snapshot.baselines ?? {}) : [];
  return (
    <div className={`${f.root} ${s.page}`}>
      <PageHeader
        eyebrow="Evaluate"
        title="Verify this checkout"
        description="A generated snapshot of reproducible checks and deterministic control outcomes. A check is not recorded when its command was not run for the snapshot."
        actions={
          snapshot ? (
            <span className={s.generated}>
              Generated {stamp(snapshot.generated_at)}
            </span>
          ) : undefined
        }
      />
      {error ? (
        <section aria-labelledby="verify-checks-title" className={f.section} data-first="">
          <div className={f.split}>
            <h2 className={f.sectionTitle} id="verify-checks-title">
              Checks
            </h2>
            <div className={f.splitBody}>
              <p className={f.notice} data-tone="error">
                <Mark state="fail" />
                <span>Verification snapshot could not be read. {error}</span>
              </p>
            </div>
          </div>
        </section>
      ) : !snapshot ? (
        <section aria-labelledby="verify-checks-title" className={f.section} data-first="">
          <div className={f.split}>
            <h2 className={f.sectionTitle} id="verify-checks-title">
              Checks
            </h2>
            <div className={f.splitBody}>
              <p className={f.plain}>
                No verification snapshot has been generated. Generate one locally: a check that is not run stays
                marked as not recorded.
              </p>
              <CommandFrame command={generate} label="Generate the snapshot" />
            </div>
          </div>
        </section>
      ) : (
        <>
          <section aria-labelledby="verify-checks-title" className={f.section} data-first="">
            <h2 className="ui-visually-hidden" id="verify-checks-title">
              Checks
            </h2>
            <div className={s.totals}>
              <p className={s.statement}>
                {checks.length} checks · {passing} passing
                {failing ? ` · ${failing} failing` : ""}
                {unknown ? ` · ${unknown} not recorded in this snapshot` : ""}
              </p>
              <ul aria-label="Check marks" className={f.legend}>
                <li>
                  <Mark state="pass" /> passing
                </li>
                <li>
                  <Mark state="fail" /> failing
                </li>
                <li>
                  <Mark state="unknown" /> not recorded
                </li>
              </ul>
            </div>
            {unknown ? (
              <div className={s.record}>
                <p className={f.hint}>
                  {unknown === checks.length ? "No check was run for this snapshot. " : ""}
                  The generator records each check it runs.
                </p>
                <CommandLine command={generate} />
              </div>
            ) : null}
            {groups.map((group) => (
              <CheckGroup group={group} key={group.name} />
            ))}
          </section>

          <section aria-labelledby="verify-controls-title" className={f.section}>
            <div className={f.sectionHead}>
              <h2 className={f.sectionTitle} id="verify-controls-title">
                Controls
              </h2>
              <p className={f.sectionNote}>
                Deterministic controls from saved local <code className={s.code}>audit_v1</code> runs. They are not
                model results.
              </p>
            </div>
            {controls.length ? (
              <Capped cap={CONTROL_CAP} className={s.list} noun="controls">
                {controls.map(([slug, row]) => (
                  <ControlLine key={slug} row={row} slug={slug} />
                ))}
              </Capped>
            ) : (
              <p className={s.none}>No control runs in this snapshot.</p>
            )}
          </section>
        </>
      )}
      <div className={s.pair}>
        <section aria-labelledby="verify-reproduce-title" className={f.section}>
          <h2 className={`${f.sectionTitle} ${s.pairTitle}`} id="verify-reproduce-title">
            Reproduce locally
          </h2>
          <CommandFrame command={reproduce} label="From the repository root" />
        </section>
        <section aria-labelledby="verify-troubleshooting-title" className={f.section}>
          <h2 className={`${f.sectionTitle} ${s.pairTitle}`} id="verify-troubleshooting-title">
            Troubleshooting
          </h2>
          <p className={f.plain}>
            Installation, stale dashboard data, missing reports and empty-run guidance are documented step by step.
          </p>
          <p className={s.go}>
            <Link className={`${f.link} ${f.tap}`} href="/docs/troubleshooting">
              Open troubleshooting <span aria-hidden="true">→</span>
            </Link>
          </p>
        </section>
      </div>
    </div>
  );
}

function CheckGroup({ group }: { group: Group }) {
  const passing = group.entries.filter((item) => item.check.status === "passing").length;
  return (
    <div className={s.group}>
      <h3 className={s.groupHead}>
        <span>{group.name}</span>
        <span className={s.groupCount}>
          {passing} of {group.entries.length} passing
        </span>
      </h3>
      <ul className={s.checks}>
        {group.entries.map(({ label, check }) => {
          const status = STATUS[check.status] ?? STATUS.unknown;
          return (
            <li className={s.check} key={label}>
              <Mark state={status.mark} />
              <span className={s.checkName}>
                <span className="ui-visually-hidden">{status.word}: </span>
                {label}
              </span>
              <span className={s.checkWhat}>{check.explanation}</span>
              <span className={s.checkCommand}>{check.command ? <CommandLine command={check.command} /> : null}</span>
              <span className={s.checkWhen} data-status={check.status}>
                <span aria-hidden="true">{status.word}</span>
                {check.checked_at ? <time dateTime={check.checked_at}>{stamp(check.checked_at)}</time> : null}
              </span>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

function ControlLine({ slug, row }: { slug: string; row: Baseline }) {
  const repaired = row.metrics?.deterministic_passes ?? null;
  // Snapshots written before the eligible count existed fall back to the case count.
  const total = row.metrics ? (row.metrics.validated_eligible_case_count ?? row.metrics.case_count) : null;
  return (
    <li className={s.control}>
      <span className={s.controlName}>{slug}</span>
      <span className={s.controlMeaning}>{row.meaning}</span>
      {row.metrics ? (
        <>
          <span className={s.controlResult}>
            {repaired != null && total != null && total <= UNIT_MAX ? (
              <span aria-hidden="true" className={s.units}>
                {Array.from({ length: total }, (_, index) => (
                  <Mark key={index} state={index < repaired ? "repaired" : "fail"} />
                ))}
              </span>
            ) : null}
            <span>
              <b>
                {repaired ?? "?"}/{total ?? "?"}
              </b>{" "}
              repaired
            </span>
          </span>
          <span className={s.controlMetrics}>
            detection F-beta {metric(row.metrics.detection_f_beta)} · validated rate{" "}
            {metric(row.metrics.validated_case_rate)}
          </span>
        </>
      ) : (
        <span className={s.controlMissing}>No saved audit_v1 control run found.</span>
      )}
    </li>
  );
}

function baselineCheck(baseline: Baseline | undefined): Check {
  if (!baseline) {
    return {
      status: "unknown",
      checked_at: null,
      command: "",
      explanation: "No saved audit_v1 control run found.",
    };
  }
  return {
    status: baseline.status,
    checked_at: baseline.checked_at,
    command: baseline.command,
    explanation: baseline.metrics
      ? `${baseline.metrics.deterministic_passes ?? "?"} of ${baseline.metrics.validated_eligible_case_count ?? baseline.metrics.case_count ?? "?"} cases repaired. Validated case rate ${metric(baseline.metrics.validated_case_rate)}.`
      : "No saved audit_v1 control run found.",
  };
}

function metric(value: number | null | undefined) {
  return value == null ? "not measured" : value.toFixed(3);
}
