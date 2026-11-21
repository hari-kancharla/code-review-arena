export type ReviewFinding = {
  title: string; summary: string; file: string; line_start: number; line_end: number;
  severity: string; evidence: string | null;
};
export type ReviewRow = {
  status: "collected" | "invalid" | "unavailable";
  parse_status: string; reason?: string | null; findings: ReviewFinding[];
  decisions: { finding_index: number; verdict: string; rationale: string; evidence: string }[];
  quality_eligible: boolean;
};
export type ReviewSide = {
  reviewer: { name: string; model: string | null; config: { measurement_kind?: string } };
  aggregate: {
    attempted_examples: number; collected_examples: number; unavailable_examples: number;
    invalid_reviewer_outputs: number; predicted_finding_total: number; unadjudicated_finding_total: number;
    issue_precision: number | null; issue_recall: number | null; clean_negative_false_alarm_rate: number | null;
  };
};
export type ReviewTrial = {
  directional_eligible: boolean; reasons: string[]; baseline: ReviewSide; candidate: ReviewSide;
  results: {
    id: string;
    source: { repository: string; pull_request: number; base_revision: string; head_revision: string };
    baseline: ReviewRow; candidate: ReviewRow;
  }[];
};
export type ReviewPilot = {
  status: string; plan_sha256: string; unique_pr_count: number; trial_count: number; planned_calls: number;
  comparisons: ReviewTrial[];
};
export type PilotLoad = { status: "ready"; report: ReviewPilot } | { status: "empty" | "invalid" | "unavailable" };

export async function fetchReviewPilot(): Promise<PilotLoad> {
  const api = (process.env.ARENA_API_URL ?? process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000").replace(/\/$/, "");
  const readToken = process.env.ARENA_API_READ_TOKEN;
  try {
    const response = await fetch(`${api}/review-pilot`, {
      cache: "no-store",
      headers: readToken ? { "x-arena-read-token": readToken } : undefined,
      signal: AbortSignal.timeout(10_000),
    });
    if (response.status === 404) return { status: "empty" };
    if (response.status === 409) return { status: "invalid" };
    if (!response.ok) return { status: "unavailable" };
    return { status: "ready", report: await response.json() as ReviewPilot };
  } catch { return { status: "unavailable" }; }
}

export function reviewSourceLabel(side: ReviewSide): string {
  if (side.reviewer.config.measurement_kind === "replay") return "Archived replay";
  if (["control", "fixture"].includes(side.reviewer.name)) return "Calibration";
  return "Captured review";
}

export function pilotSourceLabel(report: ReviewPilot): string {
  const sources = new Set(report.comparisons.flatMap((trial) => [reviewSourceLabel(trial.baseline), reviewSourceLabel(trial.candidate)]));
  if (sources.size > 1) return "Mixed sources";
  if (sources.has("Archived replay")) return "Historical replay";
  if (sources.has("Calibration")) return "Calibration";
  return "Captured reviews";
}
