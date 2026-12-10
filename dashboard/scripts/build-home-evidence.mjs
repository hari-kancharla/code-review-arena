#!/usr/bin/env node
// Builds src/data/home-evidence.json: the recorded evidence the home page replays.
//
// Every number, diff, patch and test line on the home page comes from this file, and
// this file comes from real `arena run` output. Nothing is typed in by hand.
//
// Input is a directory of published run data: `arena run` output with local
// filesystem paths redacted.
//
//   <data>/packs/<pack>.json        one pack: cases, diffs, reference patches
//   <data>/runs/<run_id>.json       one full run.json per reviewer
//
// The copy this page was built from is committed beside this script, in
// scripts/evidence-source/ (audit_v1 and its seven control runs of 2026-11-20).
//
// Usage:
//   node scripts/build-home-evidence.mjs [--data scripts/evidence-source] \
//     [--pack audit_v1] [--case security_fastapi_multitenant_admin_bypass_001]
//
// The script refuses to write output that contains a local filesystem path.

import { readFile, readdir, writeFile, mkdir } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

function parseArgs(argv) {
  const opts = {
    data: path.resolve(ROOT, "scripts/evidence-source"),
    pack: "audit_v1",
    caseId: "security_fastapi_multitenant_admin_bypass_001",
    out: path.resolve(ROOT, "src/data/home-evidence.json"),
  };
  for (let i = 0; i < argv.length; i++) {
    const value = () => argv[++i];
    if (argv[i] === "--data") opts.data = path.resolve(value());
    else if (argv[i] === "--pack") opts.pack = value();
    else if (argv[i] === "--case") opts.caseId = value();
    else if (argv[i] === "--out") opts.out = path.resolve(value());
    else throw new Error(`unknown argument: ${argv[i]}`);
  }
  return opts;
}

const readJson = async (file) => JSON.parse(await readFile(file, "utf8"));

// Display order: the two reviewers that repair the bug, then the five that only find it.
const ORDER = [
  "reference-patch",
  "control:perfect_patch",
  "control:keyword_gamer",
  "control:bad_patch",
  "shallow-patch",
  "control:malformed_patch",
  "control:detects_no_patch",
];

const reviewerId = (run) => (run.model ? `${run.reviewer}:${run.model}` : run.reviewer);

function tail(text, lines) {
  if (!text) return "";
  const rows = text.replace(/\s+$/, "").split("\n");
  return rows.slice(-lines).join("\n");
}

function caseStages(result) {
  const score = result.deterministic_case_score;
  return {
    case_id: result.case_id,
    detected: score.detected_bug,
    localized: score.localized_correctly,
    patch_provided: score.patch_provided,
    patch_applied: score.patch_applied,
    tests_ran: score.tests_ran,
    tests_passed: score.tests_passed,
    validators_ran: score.structural_validation_ran,
    validators_passed: score.structural_validation_passed,
    pass: score.deterministic_pass,
    failure_reasons: score.failure_reasons,
  };
}

function featured(result) {
  const parsed = result.response?.parsed_response ?? {};
  const finding = parsed.findings?.[0] ?? null;
  return {
    finding: finding && {
      title: finding.title,
      summary: finding.summary,
      file: finding.file,
      line_start: finding.line_start,
      line_end: finding.line_end,
      severity: finding.severity,
      category: finding.category,
      suggested_fix: finding.suggested_fix,
      confidence: finding.confidence,
    },
    evidence_status: result.scored_findings?.[0]?.evidence_status ?? null,
    is_true_positive: result.scored_findings?.[0]?.is_true_positive ?? null,
    line_match: result.line_match ?? null,
    patch: parsed.proposed_patch ?? "",
    patch_error: result.patch_error ?? null,
    patch_sha256: result.patch_sha256 ?? null,
    patch_baseline_tree: result.patch_baseline_tree ?? null,
    patch_result_tree: result.patch_result_tree ?? null,
    touched_files: result.touched_files ?? [],
    test_tail: tail(result.test_stdout_tail, 12),
    validator_results: (result.validator_results ?? []).map((v) => ({
      name: v.name ?? v.validator ?? null,
      passed: v.passed ?? null,
      message: v.message ?? v.detail ?? null,
    })),
  };
}

async function main() {
  const opts = parseArgs(process.argv.slice(2));
  const pack = await readJson(path.join(opts.data, "packs", `${opts.pack}.json`));
  const runFiles = (await readdir(path.join(opts.data, "runs"))).filter((f) => f.endsWith(".json"));
  const runs = [];
  for (const file of runFiles) {
    const run = await readJson(path.join(opts.data, "runs", file));
    if (run.benchmark_set === opts.pack && run.mode === "full") runs.push(run);
  }
  if (!runs.length) throw new Error(`no full runs for ${opts.pack} in ${opts.data}/runs`);

  const featuredCase = pack.cases.find((c) => c.id === opts.caseId);
  if (!featuredCase) throw new Error(`case ${opts.caseId} is not in ${opts.pack}`);

  // Latest run per reviewer.
  const latest = new Map();
  for (const run of runs) {
    const id = reviewerId(run);
    const seen = latest.get(id);
    if (!seen || run.completed_at > seen.completed_at) latest.set(id, run);
  }
  const ordered = [...latest.keys()].sort((a, b) => {
    const ia = ORDER.indexOf(a);
    const ib = ORDER.indexOf(b);
    return (ia === -1 ? 99 : ia) - (ib === -1 ? 99 : ib) || a.localeCompare(b);
  });

  const reviewers = ordered.map((id) => {
    const run = latest.get(id);
    const m = run.deterministic_metrics;
    const cases = run.case_results.map(caseStages);
    const result = run.case_results.find((r) => r.case_id === opts.caseId);
    if (!result) throw new Error(`${id} has no result for ${opts.caseId}`);
    return {
      id,
      kind: run.reviewer === "control" || id === "reference-patch" || id === "shallow-patch" ? "control" : "external",
      run_id: run.run_id,
      completed_at: run.completed_at,
      execution_backend: run.execution_backend,
      mode: run.mode,
      run_json_sha256: run._published?.source?.run_json_sha256 ?? null,
      harness_git_commit: run.metadata?.git_commit ?? null,
      harness_git_dirty: run.metadata?.git_dirty ?? null,
      metrics: {
        case_count: run.eligible_case_count,
        bugs_found: run.bugs_found,
        validated_passes: cases.filter((c) => c.pass).length,
        detection_f_beta: m.detection_f_beta,
        validated_case_rate: m.validated_case_rate,
        validated_case_rate_ci_low: m.validated_case_rate_ci_low,
        validated_case_rate_ci_high: m.validated_case_rate_ci_high,
        patch_apply_rate: m.patch_apply_rate,
        test_pass_rate: m.test_pass_rate,
        structural_pass_rate: m.structural_pass_rate,
        localization_rate: m.localization_rate,
        false_positives_per_case: m.false_positives_per_case,
      },
      cases,
      featured: featured(result),
    };
  });

  const evidence = {
    schema: "arena.dashboard-home-evidence/1",
    note:
      "Generated by scripts/build-home-evidence.mjs from recorded `arena run` output. Do not edit by hand.",
    pack: {
      id: pack.id,
      name: pack.name,
      origin: pack.origin,
      published_date: pack.published_date,
      checksum: pack.checksum,
      source_path: pack.source_path,
      cases: pack.cases.map((c) => ({
        id: c.id,
        title: c.title,
        category: c.category,
        severity: c.severity,
        stack: c.stack,
      })),
    },
    featured_case: {
      id: featuredCase.id,
      title: featuredCase.title,
      description: featuredCase.description,
      category: featuredCase.category,
      severity: featuredCase.severity,
      stack: featuredCase.stack,
      test_command: featuredCase.test_command,
      validators: featuredCase.structural_validators,
      bug_summary: featuredCase.bugs?.[0]?.summary ?? null,
      bug_files: featuredCase.bugs?.[0]?.files ?? [],
      diff: featuredCase.diff,
      reference_patch: featuredCase.reference_patch,
    },
    reviewers,
  };

  const text = `${JSON.stringify(evidence, null, 2)}\n`;
  const leak = text.match(/\/(Users|home|private|Volumes|var\/folders)\/[^\s"\\]+/);
  if (leak) throw new Error(`refusing to write a local path into public data: ${leak[0]}`);

  await mkdir(path.dirname(opts.out), { recursive: true });
  await writeFile(opts.out, text);
  const found = reviewers.filter((r) => r.metrics.detection_f_beta === 1).length;
  const fixed = reviewers.filter((r) => r.metrics.validated_case_rate === 1).length;
  console.log(
    `wrote ${path.relative(ROOT, opts.out)}: ${reviewers.length} reviewers on ${pack.id} ` +
      `(${found} find every bug, ${fixed} repair every bug), ${(text.length / 1024).toFixed(1)} kB`,
  );
}

main().catch((error) => {
  console.error(error.message);
  process.exit(1);
});
