const api = process.env.ARENA_API_URL ?? process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export async function fetchJson<T>(path: string): Promise<T> {
  const readToken = process.env.ARENA_API_READ_TOKEN;
  const response = await fetch(`${api}${path}`, {
    cache: "no-store",
    headers: readToken ? { "x-arena-read-token": readToken } : undefined,
  });
  if (!response.ok) throw new Error(`API request failed: ${response.status}`);
  return response.json() as Promise<T>;
}

export async function postJson<T>(path: string, body: unknown): Promise<T> {
  const response = await fetch(`/api/arena${path}`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!response.ok) {
    const detail = await response.text();
    throw new Error(detail || `API request failed: ${response.status}`);
  }
  return response.json() as Promise<T>;
}

export type LeaderboardRow = {
  reviewer: string;
  model: string;
  mode: "review" | "patch" | "full";
  score: number;
  bugs_found: number;
  case_count: number;
  false_positives: number;
  cost: number;
  latency_ms: number;
  run_id: string;
  history_count: number;
  completed_at: string;
  benchmark_set?: string;
  pack_checksum?: string | null;
  pack_snapshot_digest?: string | null;
  reviewer_config_sha256?: string | null;
  detail_available?: boolean;
  deterministic_passes: number | null;
  // Denominator for deterministic_passes: the execution-backed cases only,
  // which is what validated_case_rate is computed over. Optional because rows
  // stored before this field existed carry no value; fall back to case_count.
  validated_eligible_case_count?: number | null;
  deterministic_metrics: DeterministicMetrics | null;
  // Whether this run meets the default comparability policy (Docker-backed, full
  // coverage, externally verified pack, exact reviewer output). Absent on rows
  // from an API predating the field; only `false` asserts "not comparable".
  verified?: boolean;
  verification_reasons?: string[];
  // Where the row came from. "shipped-snapshot" rows are the committed audit
  // results that ship with the repo, NOT the viewer's own runs, and must always be
  // labelled as such rather than presented as live results.
  source?: "live" | "shipped-snapshot";
  attestation?: AttestationVerification | null;
  attestation_omitted?: boolean;
};

export type DeterministicMetrics = {
  detection_precision: number;
  detection_recall: number;
  detection_f1: number;
  detection_f_beta: number;
  validated_precision: number;
  validated_recall: number;
  validated_f1: number;
  validated_f_beta: number;
  beta: number;
  // null when the run had no execution-backed case: the rate was not measured,
  // which is different from a reviewer that repaired nothing.
  deterministic_pass_rate: number | null;
  validated_case_rate: number | null;
  validated_case_rate_ci_low?: number | null;
  validated_case_rate_ci_high?: number | null;
  validated_eligible_case_count?: number | null;
  non_execution_backed_case_count?: number | null;
  complete_repair_rate: number | null;
  bug_completeness_rate: number;
  supported_claim_rate: number | null;
  patch_apply_rate: number | null;
  test_pass_rate: number | null;
  structural_pass_rate: number | null;
  false_positives_per_case: number;
  cost_per_validated_fix: number | null;
  latency_per_case_ms: number;
};

export type CaseSummary = {
  id: string;
  benchmark_set: "v1" | "audit_v1" | "audit_v2";
  title: string;
  category: string;
  severity: string;
  stack: string[];
  ground_truth_summary: string;
  validation: {
    patch_required: boolean;
    tests_required: boolean;
    structural_validators: string[];
  };
  execution: {
    run_tests: boolean;
    test_command: string | null;
  };
};

export type Breakdown = {
  concept_match: number;
  file_match: number;
  line_overlap: number;
  severity_match: number;
  fix_quality: number;
  no_false_positives: number;
  false_positive_penalty: number;
  invalid_json_penalty: number;
  total: number;
};

export type Finding = {
  title: string;
  summary: string;
  category: string;
  severity: string;
  file: string;
  line_start: number;
  line_end: number;
  evidence: string;
  suggested_fix: string | null;
  suggested_patch: string | null;
  replacement_code: string | null;
  patch_confidence: number | null;
  confidence: number;
};

export type CaseResult = {
  case_id: string;
  title: string;
  category: string;
  severity: string;
  ground_truth_summary: string;
  score: number;
  bug_found: boolean;
  correct_file: boolean;
  correct_line: boolean;
  line_match: string;
  false_positive_count: number;
  test_output: string;
  review_quality_score: number | null;
  patch_provided: boolean;
  patch_applied: boolean;
  execution_backend: string;
  static_analysis_backend: string;
  patch_error: string | null;
  touched_files: string[];
  execution_error?: string | null;
  pre_review_execution_attempted?: boolean;
  pre_review_execution_backend?: string;
  pre_review_static_analysis_backend?: string;
  pre_review_execution_image_ref?: string | null;
  pre_review_execution_image_id?: string | null;
  pre_review_execution_image_digest?: string | null;
  tests_ran: boolean;
  tests_passed: boolean | null;
  test_stdout_tail: string;
  test_stderr_tail: string;
  test_evidence_scope: "candidate_influenced" | "runner_attested" | null;
  junit_report_sha256: string | null;
  junit_node_ids_sha256: string | null;
  junit_test_count: number | null;
  validators_run: string[];
  validators_passed: boolean | null;
  validator_results: Array<{
    name: string;
    passed: boolean;
    confidence: number;
    message: string;
    evidence: string[];
    error: string | null;
  }>;
  deterministic_pass: boolean | null;
  failure_reasons: string[];
  raw_suggested_patch: string | null;
  breakdown: Breakdown;
  scored_findings: Array<{
    finding: Finding;
    is_true_positive: boolean;
    is_neutral: boolean;
    matched_bug_index: number | null;
    evidence_status: string | null;
    false_positive_reason: string | null;
  }>;
};

export const trustReasonLabels: Record<string, string> = {
  legacy_schema: "Legacy validity schema",
  unsupported_schema: "Unsupported future schema",
  run_not_complete: "Run not complete",
  evaluation_scope_not_full_pack: "Focused or unknown evaluation scope",
  execution_not_docker: "Execution not isolated in Docker",
  static_analysis_not_docker: "Static analysis not isolated in Docker",
  static_analysis_backend_unknown: "Static-analysis backend unknown",
  dirty_or_unknown_harness: "Arena harness revision is dirty or unknown",
  harness_source_digest_missing: "Arena harness source digest missing",
  machine_test_evidence_missing: "Machine-readable test evidence is missing",
  candidate_test_evidence_untrusted: "Test evidence remains candidate-influenced",
  incomplete_coverage: "Incomplete pack coverage",
  pack_digest_not_externally_verified: "No external pack trust anchor",
  pack_release_proof_missing: "Publisher-signed pack release proof missing",
  pack_release_proof_invalid: "Pack release proof is malformed",
  pack_release_proof_digest_mismatch: "Pack release proof digest does not match",
  reviewer_output_not_exact: "Reviewer output not exact",
  reviewer_oracle_reachable_or_unknown: "Oracle boundary reachable or unknown",
  reviewer_metadata_revealed_or_unknown: "Reviewer metadata revealed or unknown",
  reviewer_test_output_revealed_or_unknown: "Pre-patch tests revealed or unknown",
  pre_review_evidence_revealed: "Pre-review execution evidence was revealed",
  pack_checksum_missing: "Pack digest missing",
  snapshot_integrity_not_verified: "Snapshot integrity unverified",
  snapshot_manifest_missing: "Snapshot seal missing",
  execution_image_identity_unverified: "Test image identity unverified",
  reviewer_config_identity_missing: "Reviewer config digest missing",
  reviewer_image_identity_missing: "Reviewer image identity missing",
};

export function trustReasonLabel(code: string) {
  return trustReasonLabels[code] ?? code;
}

export type AttestationVerification = {
  ok: boolean;
  assurance: "self_reported" | "runner_attested";
  official_verified: false;
  key_id: string | null;
  bundle_id: string | null;
  statement_id: string | null;
  reasons: string[];
  error: string | null;
};

export type TrustDecision = {
  policy_version: number;
  assurance?: "self_reported" | "runner_attested";
  official_verified?: boolean;
  eligible: boolean;
  integrity_admissible: boolean;
  reasons: string[];
  attestation?: AttestationVerification;
};

export type ExperimentSummary = {
  id: string;
  name: string;
  description: string;
  benchmark_set: string;
  pack_checksum: string | null;
  snapshot_manifest_digest: string | null;
  protocol_digest: string;
  visibility: "private" | "public";
  baseline_variant_id: string | null;
  baseline_run_id: string | null;
  created_at: string;
  variant_count: number;
  run_count: number;
};

export type ExperimentVariant = {
  id: string;
  experiment_id: string;
  name: string;
  reviewer: string;
  model: string | null;
  reviewer_config_sha256: string | null;
  mode: "review" | "patch" | "full";
  role: "baseline" | "candidate" | "control" | "ablation";
  created_at: string;
};

export type ExperimentRun = {
  experiment_id: string;
  variant_id: string;
  run_id: string;
  trial_index: number;
  protocol_eligible: boolean;
  protocol_reasons: string[];
  trust_eligible: boolean;
  attestation_ok: boolean | null;
  created_at: string;
};

export type AggregateMetric = {
  name: string;
  mean: number | null;
  standard_deviation: number | null;
  numerator: number | null;
  denominator: number | null;
  ci_low: number | null;
  ci_high: number | null;
};

export type VariantAggregate = {
  variant: ExperimentVariant;
  run_count: number;
  comparable_run_count: number;
  policy_eligible_run_count: number;
  runner_attested_run_count: number;
  attempted_validated_case_rate: number | null;
  validated_case_rate_delta_vs_baseline: number | null;
  paired_trial_count: number;
  paired_discordant_case_count: number;
  paired_validation_p_value: number | null;
  total_cost: number;
  total_latency_ms: number;
  metrics: AggregateMetric[];
};

export type ExperimentDetail = ExperimentSummary & {
  variants: ExperimentVariant[];
  runs: ExperimentRun[];
  aggregates: VariantAggregate[];
};

export type RunDetail = {
  run_id: string;
  benchmark_set: string;
  reviewer: string;
  model: string;
  total_score: number;
  bugs_found: number;
  correct_files: number;
  correct_lines: number;
  false_positives: number;
  total_cost: number;
  total_latency_ms: number;
  deterministic_metrics: DeterministicMetrics | null;
  mode: "review" | "patch" | "full";
  beta: number;
  started_at: string;
  completed_at: string;
  schema_version: number;
  run_status: string;
  execution_backend: string;
  static_analysis_backend: string;
  coverage_rate: number;
  completed_case_count: number;
  failed_case_count: number;
  skipped_case_count: number;
  eligible_case_count: number;
  budget_stopped_reason: string | null;
  skipped_case_ids: string[];
  metadata: {
    prompt_version: string;
    benchmark_version: string;
    temperature: number;
    git_commit: string | null;
    git_dirty: boolean | null;
    docker_runtime?: string | null;
    metadata_assisted?: boolean | null;
    test_assisted?: boolean | null;
    pre_review_execution_backend?: string;
    pre_review_static_analysis_backend?: string;
    pre_review_evidence_revealed?: boolean;
    reviewer_oracle_reachable: boolean | null;
    reviewer_image_digest: string | null;
    reviewer_image_id?: string | null;
    reviewer_config_sha256?: string | null;
    reviewer_containerized?: boolean;
    execution_images?: Array<{
      image_ref: string;
      image_id: string;
      image_digest: string | null;
    }>;
    execution_identity_verified?: boolean;
    reviewer_retrieval: "none" | "enabled" | "unknown";
    pack_id?: string | null;
     selected_case_id?: string | null;
     evaluation_scope?: "full-pack" | "single-case" | null;
     pack_checksum: string | null;

    pack_checksum_verified: boolean | null;
    pack_digest_externally_verified: boolean;
    pack_release_statement_sha256: string | null;
    pack_release_key_id: string | null;
    pack_release_envelope_sha256: string | null;
    pack_release_proof_required?: boolean;
    pack_release_proof_verified?: boolean;
    pack_release_envelope?: Record<string, unknown> | null;
    snapshot_manifest_digest: string | null;
    snapshot_integrity_verified: boolean | null;
    reviewer_parse_status_counts: Record<string, number>;
    non_exact_output_used: boolean | null;
  };
  comparability?: TrustDecision;
  case_results: CaseResult[];
};

export type RunSummary = {
  id: string;
  reviewer: string;
  model: string;
  benchmark_set: string;
  total_score: number;
  total_cost: number;
  total_latency_ms: number;
  completed_at: string;
  beta: number | null;
  detection_f_beta: number | null;
  validated_f_beta: number | null;
  validated_case_rate: number | null;
  deterministic_pass_rate: number | null;
  patch_apply_rate: number | null;
  structural_pass_rate: number | null;
  test_pass_rate: number | null;
  // Run validity. Nullable because rows written before v2 carry no validity at
  // all; the badge treats unknown as untrusted rather than as success.
  schema_version: number | null;
  run_status: string | null;
  execution_backend: string | null;
  static_analysis_backend: string | null;
  coverage_rate: number | null;
  completed_case_count: number | null;
  failed_case_count: number | null;
  skipped_case_count: number | null;
  eligible_case_count: number | null;
  comparability?: TrustDecision | null;
  attestation?: AttestationVerification;
  attestation_omitted?: boolean;
};

export type ComparisonSide = {
  run_id: string;
  reviewer: string;
  model: string | null;
  benchmark_set: string;
  mode: "review" | "patch" | "full";
  pack_checksum: string | null;
  snapshot_manifest_digest: string | null;
  reviewer_config_sha256: string | null;
  execution_backend: string;
  static_analysis_backend: string;
  coverage_rate: number;
  total_cost: number;
  latency_ms: number;
  metrics: DeterministicMetrics | null;
  trust: TrustDecision;
};

type ComparisonFinding = {
  finding_id: string;
  title: string;
  file: string;
  line_start: number;
  line_end: number;
  summary: string;
  suggested_fix: string | null;
  severity: string;
  category: string;
  true_positive: boolean;
  neutral: boolean;
  matched_bug_index: number | null;
};

type ComparisonCaseSide = {
  reviewer_response_sha256: string;
  scored_findings_sha256: string;
  suggested_patch_sha256: string | null;
  applied_patch_sha256: string | null;
  test_stdout_sha256: string;
  test_stderr_sha256: string;
  validator_results_sha256: string;
  execution_backend: string;
  static_analysis_backend: string;
  execution_image_ref: string | null;
  execution_image_id: string | null;
  execution_image_digest: string | null;
  findings: ComparisonFinding[];
  detected: boolean;
  localized: boolean;
  score: number;
  false_positive_count: number;
  patch_provided: boolean;
  patch_applied: boolean;
  tests_ran: boolean;
  tests_passed: boolean | null;
  test_evidence_scope: "candidate_influenced" | "runner_attested" | null;
  junit_report_sha256: string | null;
  junit_node_ids_sha256: string | null;
  junit_test_count: number | null;
  validators_run: string[];
  validators_passed: boolean | null;
  validation_eligible: boolean;
  bug_repairs: Array<{ bug_id: string; detected: boolean; repaired: boolean }>;
  deterministic_pass: boolean | null;
  failure_reasons: string[];
};

type BugAttribution = {
  bug_id: string;
  baseline_detected: boolean | null;
  candidate_detected: boolean | null;
  detection_state:
    | "detected_by_both"
    | "detected_by_baseline_only"
    | "detected_by_candidate_only"
    | "detected_by_neither"
    | "baseline_attribution_only"
    | "candidate_attribution_only"
    | "baseline_missed"
    | "candidate_missed"
    | "not_attributed"
    | "not_comparable";
  evidence_scope: "case_suite_not_per_bug";
  baseline_in_suite_validation: boolean | null;
  candidate_in_suite_validation: boolean | null;
};

type MetricComparison = {
  baseline: number | null;
  candidate: number | null;
  delta: number | null;
  baseline_ci_low: number | null;
  baseline_ci_high: number | null;
  candidate_ci_low: number | null;
  candidate_ci_high: number | null;
  baseline_denominator: number | null;
  candidate_denominator: number | null;
  denominator_label: string | null;
  baseline_support_counts: {
    true_positive: number;
    false_positive: number;
    false_negative: number;
  } | null;
  candidate_support_counts: {
    true_positive: number;
    false_positive: number;
    false_negative: number;
  } | null;
};

type OutcomeTransition =
  | "improved"
  | "regressed"
  | "unchanged"
  | "fail_to_pass"
  | "pass_to_fail"
  | "same_outcome"
  | "not_validated"
  | "unknown"
  | "not_comparable";

type EvidenceTransition =
  | "improved"
  | "regressed"
  | "changed"
  | "unchanged"
  | "unknown"
  | "not_comparable";

export type CaseComparison = {
  case_id: string;
  title: string;
  category: string;
  severity: string;
  validation_eligible: boolean;
  transition: OutcomeTransition;
  detection_transition: EvidenceTransition;
  localization_transition: EvidenceTransition;
  false_positive_transition: "increased" | "decreased" | "unchanged" | "unknown" | "not_comparable";
  evidence_changed: boolean;
  evidence_differences: Array<
    | "reviewer_response"
    | "findings"
    | "patch"
    | "tests"
    | "validators"
    | "execution"
    | "bug_attribution"
  >;
  bugs: BugAttribution[];
  baseline: ComparisonCaseSide | null;
  candidate: ComparisonCaseSide | null;
  resolved_failure_reasons: string[];
  new_failure_reasons: string[];
  baseline_evidence_url: string;
  candidate_evidence_url: string;
};

export type RunComparison = {
  alignment_eligible: boolean;
  directional_eligible: boolean;
  reasons: string[];
  baseline: ComparisonSide;
  candidate: ComparisonSide;
  summary: {
    case_count: number;
    validation_case_count: number;
    improved: number;
    regressed: number;
    unchanged: number;
    fail_to_pass: number;
    pass_to_fail: number;
    same_outcome: number;
    not_validated: number;
    unknown: number;
    not_comparable: number;
    discordant_case_count: number;
    paired_validation_p_value: number | null;
    validated_case_rate_delta: number | null;
    detection_f_beta_delta: number | null;
    test_pass_rate_delta: number | null;
    patch_apply_rate_delta: number | null;
    false_positives_per_case_delta: number | null;
    latency_per_case_ms_delta: number | null;
    cost_per_validated_fix_delta: number | null;
    metric_comparison: Record<string, MetricComparison>;
  };
  cases: CaseComparison[];
};

export type CaseTrace = CaseResult & {
  diff?: string;
  stack?: string[];
  pack_drifted: boolean;
  recorded_pack_checksum?: string;
  current_pack_checksum?: string | null;
  recorded_snapshot_manifest_digest?: string | null;
  current_snapshot_manifest_digest?: string | null;
  ground_truth?: {
    primary_bug: {
      summary: string;
      files: Array<{ path: string; line_ranges: Array<{ start: number; end: number }> }>;
      concepts: string[];
      acceptable_fix_keywords: string[];
    };
  };
};
