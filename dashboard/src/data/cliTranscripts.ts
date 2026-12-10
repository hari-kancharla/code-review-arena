// Recorded CLI sessions shown in the hero terminal and the quickstart.
//
// Every line below is recorded output from this repository's `arena` CLI (commit
// a95c890, version 0.2.0, trusted-local backend), captured on 2026-11-21 against
// benchmark_sets/audit_v1. Lines are verbatim; long lines are re-wrapped by the
// terminal, and the exposure-analysis and per-dimension lines are omitted for length. Re-record by
// running the commands as written.

export type TranscriptTone = "out" | "dim" | "strong" | "pass" | "fail";

export type TranscriptLine = { text: string; tone?: TranscriptTone };

export type Transcript = {
  id: string;
  tab: string;
  /** The command exactly as typed (one line). */
  command: string;
  /** The same command broken across lines for display. */
  display: string[];
  lines: TranscriptLine[];
  verdict: { tone: "pass" | "fail"; label: string };
};

const CASE = "security_fastapi_multitenant_admin_bypass_001";

export const HERO_TRANSCRIPTS: Transcript[] = [
  {
    id: "keyword-gamer",
    tab: "control:keyword_gamer",
    command: `arena run benchmark_sets/audit_v1 --case-id ${CASE} --reviewer control:keyword_gamer --mode full --allow-local-execution`,
    display: [
      "arena run benchmark_sets/audit_v1 \\",
      `  --case-id ${CASE} \\`,
      "  --reviewer control:keyword_gamer --mode full \\",
      "  --allow-local-execution",
    ],
    lines: [
      { text: "Execution backend: trusted-local (explicit host execution; not isolated)", tone: "dim" },
      { text: "REPAIR FAILED  0/1 patches passed the gates (bugs detected in 1 of 1 cases)", tone: "fail" },
      { text: "Completed 2026-11-21_03-04-42: review_quality_score=93.0, bugs=1/1, false_positives=0" },
      { text: "Detection: detection_f_beta=1.000", tone: "strong" },
      {
        text: "Validation: passes=0/1, validated_case_rate=0.0%, validated_f_beta=0.000 (deprecated), patch_apply_rate=100.0%, structural_pass_rate=0.0%",
        tone: "strong",
      },
      { text: "Repair confidence: strong=0, basic=0, unvalidated=1", tone: "dim" },
    ],
    verdict: { tone: "fail", label: "Bug detected, repair failed." },
  },
  {
    id: "reference-patch",
    tab: "reference-patch",
    command: `arena run benchmark_sets/audit_v1 --case-id ${CASE} --reviewer reference-patch --mode full --allow-local-execution`,
    display: [
      "arena run benchmark_sets/audit_v1 \\",
      `  --case-id ${CASE} \\`,
      "  --reviewer reference-patch --mode full \\",
      "  --allow-local-execution",
    ],
    lines: [
      { text: "Execution backend: trusted-local (explicit host execution; not isolated)", tone: "dim" },
      {
        text: "REPAIR PASSED  1/1 patches passed the gates; test evidence is candidate-influenced (not runner-attested), so treat as unverified",
        tone: "pass",
      },
      { text: "Completed 2026-11-21_03-04-40: review_quality_score=100.0, bugs=1/1, false_positives=0" },
      { text: "Detection: detection_f_beta=1.000", tone: "strong" },
      {
        text: "Validation: passes=1/1, validated_case_rate=100.0%, validated_f_beta=1.000 (deprecated), patch_apply_rate=100.0%, structural_pass_rate=100.0%",
        tone: "strong",
      },
      { text: "Repair confidence: strong=1, basic=0, unvalidated=0", tone: "dim" },
    ],
    verdict: { tone: "pass", label: "Bug detected, repair passed." },
  },
  {
    id: "verify-run",
    tab: "verify-run",
    command: "arena verify-run runs/<run_id>",
    display: ["arena verify-run runs/2026-11-21_03-04-40"],
    lines: [
      {
        text: "VERIFIED evidence bundle fc56861599a3d63bd413e59a7c1e15ce8adeb7cfcc882384dade64c20a160a1f",
        tone: "pass",
      },
    ],
    verdict: { tone: "pass", label: "Evidence bundle verified." },
  },
];

export type QuickstartStep = {
  title: string;
  note: string;
  command: string;
  output: TranscriptLine[];
};

export const QUICKSTART_STEPS: QuickstartStep[] = [
  {
    title: "Install",
    note: "Python 3.11 or newer. No provider credentials.",
    command: 'python3 -m venv .venv && source .venv/bin/activate && python -m pip install -e ".[dev]"',
    output: [],
  },
  {
    title: "Validate the pack",
    note: "Checks every case in the pack before anything runs.",
    command: "arena validate benchmark_sets/audit_v1",
    output: [{ text: "Valid benchmark set: benchmark_sets/audit_v1", tone: "pass" }],
  },
  {
    title: "Run one repair gate",
    note: "Runs reference-patch on one case: apply the patch, run the tests, run the validators.",
    command: `arena run benchmark_sets/audit_v1 --case-id ${CASE} --reviewer reference-patch --mode full --allow-local-execution`,
    output: [
      {
        text: "REPAIR PASSED  1/1 patches passed the gates; test evidence is candidate-influenced (not runner-attested), so treat as unverified",
        tone: "pass",
      },
      { text: "Detection: detection_f_beta=1.000" },
      {
        text: "Validation: passes=1/1, validated_case_rate=100.0%, validated_f_beta=1.000 (deprecated), patch_apply_rate=100.0%, structural_pass_rate=100.0%",
      },
    ],
  },
  {
    title: "Verify the evidence",
    note: "Recomputes the bundle the run wrote, so a published number can be checked.",
    command: "arena verify-run runs/<run_id>",
    output: [
      {
        text: "VERIFIED evidence bundle fc56861599a3d63bd413e59a7c1e15ce8adeb7cfcc882384dade64c20a160a1f",
        tone: "pass",
      },
    ],
  },
];
