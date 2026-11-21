import type { CaseTrace } from "../../lib/api";

/** The reviewer response as the case trace endpoint returns it. */
export type ReviewerResponse = {
  raw_response?: string | null;
  invalid_output?: boolean;
  parse_attempts?: number | null;
  parse_status?: string | null;
  parse_actions?: string[];
  input_finding_count?: number | null;
  retained_finding_count?: number | null;
  dropped_finding_count?: number | null;
  parse_error_summary?: string | null;
  latency_ms?: number | null;
  input_tokens?: number | null;
  output_tokens?: number | null;
  estimated_cost?: number | null;
  tool_usage?: unknown[];
};

/**
 * Everything the case trace endpoint returns. The shared CaseTrace type lists the
 * fields the older page read; the endpoint also sends the reviewer response, the
 * patch and tree digests and the per-case status, all optional here because stored
 * runs from earlier schema versions do not carry them.
 */
export type TraceRecord = CaseTrace & {
  response?: ReviewerResponse | null;
  bugs_total?: number | null;
  bugs_matched?: number | null;
  context_truncated?: boolean | null;
  patch_sha256?: string | null;
  patch_object_format?: string | null;
  patch_baseline_tree?: string | null;
  patch_result_tree?: string | null;
  git_diagnostic?: string | null;
  patch_added?: string[];
  patch_deleted?: string[];
  patch_mode_changes?: string[];
  case_status?: string | null;
  repair_confidence?: string | null;
  execution_image_ref?: string | null;
  execution_image_id?: string | null;
  execution_image_digest?: string | null;
  execution_unavailable?: boolean | null;
};

/** Run mode, when the page could read the run. Review mode asks for findings only. */
export type RunMode = "review" | "patch" | "full" | null;
