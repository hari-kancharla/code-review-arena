// The evidence ledger for one run: every trust fact the run recorded, sorted into
// four questions, each with the mark the default policy gives it. Built from the
// run detail response only; the policy verdict itself comes from the API.

import type { CaseResult, RunDetail, TrustDecision } from "../../lib/api";

/** pass: meets the default policy. fail: recorded, does not meet it. unknown: not recorded. none: nothing to check. */
export type EvidenceState = "pass" | "fail" | "unknown" | "none";

/** A value is plain text, or a digest that is shown shortened with the full value on hover. */
export type EvidencePart = string | { hash: string };

export type EvidenceLine = {
  name: string;
  state: EvidenceState;
  parts: EvidencePart[];
  /** The policy reason in a sentence, where the API gave a reason code for this line. */
  why?: string;
  /** False for facts the default policy does not rule on. */
  counted: boolean;
};

export type EvidenceGroup = { title: string; lines: EvidenceLine[] };

export type Evidence = {
  /** Overall trust status, lower case, as the list pages print it. */
  status: "invalid evidence" | "policy eligible" | "inspect only";
  eligible: boolean;
  /** One line: the status and how many checks miss the policy. */
  statement: string;
  /** What a clean result still does not establish. Only set when no reason applies. */
  note: string | null;
  groups: EvidenceGroup[];
  failing: number;
  missing: number;
};

export const STATE_WORDS: Record<EvidenceState, string> = {
  pass: "meets policy",
  fail: "does not meet policy",
  unknown: "not recorded",
  none: "nothing to check",
};

const REASON_TEXT: Record<string, string> = {
  legacy_schema: "The run predates the v2 validity schema.",
  unsupported_schema: "The run uses a newer schema this dashboard cannot verify.",
  run_not_complete: "The harness did not mark the run complete.",
  evaluation_scope_not_full_pack: "The run evaluated a focused case or has an unknown population scope.",
  execution_not_docker: "Tests ran outside the isolated Docker backend.",
  static_analysis_not_docker: "Static analysis ran outside the isolated Docker backend.",
  static_analysis_backend_unknown: "The static-analysis execution backend is unknown.",
  dirty_or_unknown_harness: "The Arena harness working tree was dirty or could not be identified.",
  harness_source_digest_missing: "The Arena harness source-tree digest was not recorded.",
  machine_test_evidence_missing: "An execution-backed case lacks bounded JUnit test evidence.",
  candidate_test_evidence_untrusted: "Test evidence was produced inside candidate-influenced execution.",
  incomplete_coverage: "The run did not evaluate the complete pack.",
  pack_digest_not_externally_verified: "The pack digest was not pinned by an external trust anchor.",
  pack_release_proof_missing: "The external pack digest was not backed by a retained publisher release proof.",
  pack_release_proof_invalid: "The retained publisher release proof is malformed.",
  pack_release_proof_digest_mismatch: "The retained publisher release proof digest does not match.",
  reviewer_output_not_exact: "At least one response was salvaged or its exactness is unknown.",
  reviewer_oracle_reachable_or_unknown: "The reviewer could reach the answer key, or that boundary is unknown.",
  reviewer_metadata_revealed_or_unknown: "Answer-derived metadata was revealed, or that disclosure is unknown.",
  reviewer_test_output_revealed_or_unknown: "Pre-patch test output was revealed, or that disclosure is unknown.",
  pre_review_evidence_revealed: "Pre-review execution evidence was supplied to the reviewer.",
  pack_checksum_missing: "The run did not record a pack content digest.",
  snapshot_integrity_not_verified: "The immutable snapshot did not record a successful integrity verification.",
  snapshot_manifest_missing: "The run did not record a full snapshot seal.",
  execution_image_identity_unverified: "The test image identity was not recorded for every Docker case.",
  reviewer_config_identity_missing: "The reviewer configuration digest was not recorded.",
  reviewer_image_identity_missing: "The containerized reviewer's immutable image identity was not recorded.",
  trust_policy_unavailable: "This API response predates reason-coded trust decisions.",
};

// Fields the run detail endpoint returns that the shared response type does not list yet.
type Metadata = RunDetail["metadata"] & { harness_source_sha256?: string | null };
type ScoredCase = CaseResult & { deterministic_case_score?: { validation_eligible?: boolean } | null };

/** The API's trust decision, or the floor this page can derive when an older API sends none. */
export function trustDecisionFor(run: RunDetail): TrustDecision {
  if (run.comparability) return run.comparability;
  const reasons =
    run.schema_version < 2
      ? ["legacy_schema"]
      : run.schema_version > 2
        ? ["unsupported_schema"]
        : run.run_status !== "complete"
          ? ["run_not_complete"]
          : ["trust_policy_unavailable"];
  return {
    policy_version: 0,
    assurance: "self_reported",
    official_verified: false,
    eligible: false,
    integrity_admissible: run.schema_version >= 2 && run.run_status === "complete",
    reasons,
  };
}

type Check = {
  /** False when the run did not record the fact at all. */
  recorded?: boolean;
  /** Whether the recorded fact meets the default policy. */
  ok: boolean;
  /** Reason codes the API uses for this fact. */
  codes?: string[];
  /** The fact has nothing for the policy to rule on (no image, no attestation). */
  nothing?: boolean;
  counted?: boolean;
};

export function buildEvidence(run: RunDetail): Evidence {
  const trust = trustDecisionFor(run);
  const reasons = new Set(trust.reasons);
  const mapped = new Set<string>();
  const meta = run.metadata as Metadata;
  const cases = run.case_results as ScoredCase[];

  // The API stops listing reasons at the first disqualifying one (an invalid run, a
  // single-case scope), so a fact is also marked hollow when it plainly misses the
  // policy, unless the API has ruled the whole run eligible.
  const line = (name: string, parts: EvidencePart[], check: Check): EvidenceLine => {
    const codes = check.codes ?? [];
    codes.forEach((code) => mapped.add(code));
    const hit = codes.filter((code) => reasons.has(code));
    let state: EvidenceState;
    if (check.nothing && !hit.length) state = "none";
    else if (check.recorded === false) state = "unknown";
    else if (hit.length) state = "fail";
    else state = check.ok || trust.eligible ? "pass" : "fail";
    const why = hit.map((code) => REASON_TEXT[code]).filter(Boolean).join(" ") || undefined;
    return { name, state, parts, why, counted: check.counted ?? true };
  };

  /** A disclosure flag: false is the state the policy wants. */
  const withheld = (name: string, value: boolean | null | undefined, words: [string, string], codes: string[]) =>
    line(name, [value == null ? "not recorded" : value ? words[1] : words[0]], {
      recorded: value != null,
      ok: value === false,
      codes,
    });

  // ---- What was run
  const admissible = trust.integrity_admissible;
  const scope = meta.evaluation_scope ?? null;
  const coverage = run.coverage_rate;
  const coveragePercent = coverage === 1 ? 100 : Math.max(0, Math.min(99, Math.floor(coverage * 100)));
  const seal = meta.snapshot_manifest_digest;
  const sealed = meta.snapshot_integrity_verified;
  const parseCounts = Object.entries(meta.reviewer_parse_status_counts ?? {}).filter(([, count]) => count > 0);
  const nonExact = meta.non_exact_output_used;
  const outputParts: EvidencePart[] = parseCounts.length
    ? [parseCounts.map(([status, count]) => `${status}: ${count}`).join(", ")]
    : ["not recorded"];
  if (nonExact === true) outputParts.push("salvaged output used");
  if (nonExact === false && parseCounts.some(([status]) => status !== "exact")) outputParts.push("none salvaged");

  const whatWasRun: EvidenceLine[] = [
    line(
      "Integrity floor",
      admissible ? ["admissible"] : ["rejected", run.schema_version !== 2 ? `schema ${run.schema_version}` : `run ${run.run_status}`],
      { ok: admissible, codes: ["run_not_complete", "legacy_schema", "unsupported_schema"] },
    ),
    line(
      "Scope",
      [scope ?? "not recorded", ...(meta.selected_case_id ? [meta.selected_case_id] : [])],
      { recorded: scope != null, ok: scope === "full-pack", codes: ["evaluation_scope_not_full_pack"] },
    ),
    line(
      "Coverage",
      [
        `${coveragePercent}% of pack`,
        ...(run.skipped_case_count > 0 ? [`${run.skipped_case_count} skipped`] : []),
        ...(run.budget_stopped_reason ? [`stopped: ${run.budget_stopped_reason}`] : []),
      ],
      { recorded: Number.isFinite(coverage), ok: coverage === 1, codes: ["incomplete_coverage"] },
    ),
    line(
      "Pack digest",
      meta.pack_checksum
        ? [...(meta.pack_id && meta.pack_id !== run.benchmark_set ? [meta.pack_id] : []), { hash: meta.pack_checksum }]
        : ["not recorded"],
      { recorded: Boolean(meta.pack_checksum), ok: true, codes: ["pack_checksum_missing"] },
    ),
    line(
      "Snapshot seal",
      sealed == null
        ? ["not recorded", ...(seal ? [{ hash: seal }] : [])]
        : [...(sealed ? [] : ["failed"]), ...(seal ? [{ hash: seal }] : ["digest not recorded"])],
      { recorded: sealed != null, ok: sealed === true && Boolean(seal), codes: ["snapshot_integrity_not_verified", "snapshot_manifest_missing"] },
    ),
    line("Reviewer output", outputParts, { recorded: nonExact != null, ok: nonExact === false, codes: ["reviewer_output_not_exact"] }),
    line("Reviewer config", meta.reviewer_config_sha256 ? [{ hash: meta.reviewer_config_sha256 }] : ["not recorded"], {
      recorded: Boolean(meta.reviewer_config_sha256),
      ok: true,
      codes: ["reviewer_config_identity_missing"],
    }),
  ];

  // ---- Where it ran
  const backend = run.execution_backend;
  const analysis = run.static_analysis_backend;
  const imagesVerified = meta.execution_identity_verified;
  const imageIds = Array.from(new Set((meta.execution_images ?? []).map((image) => image.image_id).filter(Boolean)));
  const reviewerImage = meta.reviewer_image_digest ?? meta.reviewer_image_id ?? null;
  const dirty = meta.git_dirty;

  const whereItRan: EvidenceLine[] = [
    line("Test backend", [backend || "not recorded", ...(backend === "docker" ? [`runtime ${meta.docker_runtime ?? "default"}`] : [])], {
      recorded: Boolean(backend),
      ok: backend === "docker",
      codes: ["execution_not_docker"],
    }),
    line("Static analysis", [analysis || "not recorded"], {
      recorded: Boolean(analysis),
      ok: analysis === "docker",
      nothing: analysis === "none",
      codes: ["static_analysis_not_docker", "static_analysis_backend_unknown"],
    }),
    line(
      "Test images",
      imagesVerified === true
        ? imageIds.length
          ? imageIds.map((hash) => ({ hash }))
          : ["verified"]
        : [imagesVerified === false ? "unverified" : "not recorded"],
      { recorded: imagesVerified != null, ok: imagesVerified === true, codes: ["execution_image_identity_unverified"] },
    ),
    line(
      "Reviewer image",
      reviewerImage ? [{ hash: reviewerImage }] : [meta.reviewer_containerized === false ? "not containerized" : "not recorded"],
      {
        recorded: Boolean(reviewerImage),
        ok: true,
        nothing: !reviewerImage && meta.reviewer_containerized === false,
        codes: ["reviewer_image_identity_missing"],
      },
    ),
    line(
      "Harness",
      [meta.git_commit ?? "commit not recorded", dirty === true ? "dirty" : dirty === false ? "clean" : "state not recorded"],
      { recorded: dirty != null, ok: dirty === false, codes: ["dirty_or_unknown_harness"] },
    ),
  ];
  if (meta.harness_source_sha256 !== undefined || reasons.has("harness_source_digest_missing")) {
    whereItRan.push(
      line("Harness source", meta.harness_source_sha256 ? [{ hash: meta.harness_source_sha256 }] : ["not recorded"], {
        recorded: Boolean(meta.harness_source_sha256),
        ok: true,
        codes: ["harness_source_digest_missing"],
      }),
    );
  }

  // ---- What the reviewer saw
  const whatItSaw: EvidenceLine[] = [
    withheld("Answer key", meta.reviewer_oracle_reachable, ["unreachable", "reachable"], ["reviewer_oracle_reachable_or_unknown"]),
    withheld("Answer-derived metadata", meta.metadata_assisted, ["not revealed", "revealed"], ["reviewer_metadata_revealed_or_unknown"]),
    withheld("Pre-patch test output", meta.test_assisted, ["not revealed", "revealed"], ["reviewer_test_output_revealed_or_unknown"]),
    withheld("Pre-review evidence", meta.pre_review_evidence_revealed, ["not revealed", "revealed"], ["pre_review_evidence_revealed"]),
  ];

  // ---- Who vouches
  const attestation = trust.attestation;
  const scored = cases.some((item) => item.deterministic_case_score !== undefined);
  const backed = scored
    ? cases.filter((item) => item.deterministic_case_score?.validation_eligible === true)
    : cases.filter((item) => item.tests_ran);
  const scopes = Array.from(new Set(backed.map((item) => item.test_evidence_scope).filter((value): value is NonNullable<typeof value> => value != null)));
  const withReport = backed.filter((item) => item.junit_report_sha256 && item.junit_node_ids_sha256).length;
  const pinned = meta.pack_digest_externally_verified === true;
  const proofCodes = ["pack_release_proof_missing", "pack_release_proof_invalid", "pack_release_proof_digest_mismatch"];

  const whoVouches: EvidenceLine[] = [
    attestation?.ok
      ? line("Runner attestation", ["verified", ...[attestation.key_id, attestation.statement_id].filter((value): value is string => Boolean(value))], {
          ok: true,
          counted: false,
        })
      : attestation
        ? { name: "Runner attestation", state: "fail", parts: ["unverified", ...attestation.reasons], counted: false }
        : { name: "Runner attestation", state: "none", parts: ["self-reported"], counted: false },
    line(
      "Test evidence",
      !backed.length ? ["no execution-backed case"] : scopes.length ? scopes.map((value) => value.replaceAll("_", "-")) : ["not recorded"],
      {
        recorded: !backed.length || scopes.length > 0,
        ok: scopes.length > 0 && scopes.every((value) => value === "runner_attested"),
        nothing: !backed.length,
        codes: ["candidate_test_evidence_untrusted"],
      },
    ),
  ];
  if (backed.length || reasons.has("machine_test_evidence_missing")) {
    whoVouches.push(
      line("JUnit report", [`${withReport}/${backed.length} cases`], {
        recorded: withReport > 0,
        ok: withReport === backed.length,
        codes: ["machine_test_evidence_missing"],
      }),
    );
  }
  whoVouches.push(
    line("Pack trust anchor", pinned ? ["pinned", ...(meta.pack_release_key_id ? [meta.pack_release_key_id] : [])] : ["not pinned"], {
      ok: pinned,
      codes: ["pack_digest_not_externally_verified"],
    }),
  );
  const proof = meta.pack_release_statement_sha256;
  if (pinned || meta.pack_release_proof_required || proof || proofCodes.some((code) => reasons.has(code))) {
    whoVouches.push(
      line(
        "Pack release proof",
        reasons.has("pack_release_proof_invalid")
          ? ["malformed"]
          : reasons.has("pack_release_proof_digest_mismatch")
            ? ["digest mismatch"]
            : proof
              ? [{ hash: proof }]
              : ["not recorded"],
        {
          recorded: Boolean(proof) || reasons.has("pack_release_proof_invalid") || reasons.has("pack_release_proof_digest_mismatch"),
          ok: Boolean(proof) && (!meta.pack_release_proof_required || meta.pack_release_proof_verified === true),
          codes: proofCodes,
        },
      ),
    );
  }
  if (reasons.has("trust_policy_unavailable")) {
    whoVouches.push(line("Trust decision", ["not in API response"], { recorded: false, ok: false, codes: ["trust_policy_unavailable"] }));
  }
  // A reason code this page has no line for still gets one, so no reason is dropped.
  for (const code of trust.reasons) {
    if (!mapped.has(code)) whoVouches.push({ name: "Policy reason", state: "fail", parts: [code], why: REASON_TEXT[code], counted: true });
  }

  const groups: EvidenceGroup[] = [
    { title: "What was run", lines: whatWasRun },
    { title: "Where it ran", lines: whereItRan },
    { title: "What the reviewer saw", lines: whatItSaw },
    { title: "Who vouches", lines: whoVouches },
  ];

  const counted = groups.flatMap((group) => group.lines).filter((item) => item.counted);
  const failing = counted.filter((item) => item.state === "fail").length;
  const missing = counted.filter((item) => item.state === "unknown").length;
  const status: Evidence["status"] = !admissible ? "invalid evidence" : trust.eligible ? "policy eligible" : "inspect only";
  const details: string[] = [];
  if (failing) details.push(`${failing} ${failing === 1 ? "check does" : "checks do"} not meet the default policy`);
  if (missing) details.push(`${missing} not recorded`);
  if (!details.length) details.push(trust.eligible ? "every check meets the default policy" : "the default policy is not satisfied");
  // An attestation that failed verification is outside the default policy, so it is named, not counted.
  if (attestation && !attestation.ok) details.push("runner attestation unverified");

  return {
    status,
    eligible: trust.eligible,
    statement: `${status[0].toUpperCase()}${status.slice(1)}: ${details.join(", ")}`,
    note: trust.reasons.length
      ? null
      : attestation?.ok
        ? "An external trust store verified an Ed25519 signature over the recursive artifact inventory. Test semantics remain candidate-influenced and model identity is declared-only; this is not independently official-verified."
        : "This self-reported run satisfies the current v2 comparability policy; no trusted runner attestation is verified, and it is not independently official-verified.",
    groups,
    failing,
    missing,
  };
}

/** First 8 and last 6 characters of a digest, keeping any "sha256:" prefix. */
export function shortHash(value: string) {
  const match = /^([a-z0-9]+:)?([0-9a-f]{20,})$/i.exec(value);
  if (match) return `${match[1] ?? ""}${match[2].slice(0, 8)}…${match[2].slice(-6)}`;
  return value.length > 24 ? `${value.slice(0, 8)}…${value.slice(-6)}` : value;
}
