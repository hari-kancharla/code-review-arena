# Code Review Arena

**A focused repair gate for AI code-review agents.** It answers one question: does the reviewer’s proposed patch actually work on a pinned case?

[![CI](https://github.com/hari-kancharla/code-review-arena/actions/workflows/ci.yml/badge.svg)](https://github.com/hari-kancharla/code-review-arena/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](pyproject.toml)

## About

Code Review Arena is a local verification harness for patch-capable review agents. It
applies a reviewer’s suggested patch to one pinned case, runs the required tests and
validators, and reports one of three honest outcomes: **repair verified**, **repair
failed**, or **not measured**. Detection is recorded separately; a finding without a
working patch is not treated as a successful repair.

This is deliberately **not** a current model leaderboard. The public corpus is small and
authored, and the published report snapshots contain controls rather than current
external-agent results. Use the full-pack commands for calibration, and use
`--case-id` when you want a focused repair gate.

## How it works

Each case is a seeded pull request with one or more known bugs, the files a fix should
touch, and the checks a fix must pass. The reviewer payload is blind: case id, stack,
the diff, and a bounded set of relevant files, with no title, description, category,
severity, or any ground truth, and no pre-patch test or static-analysis output (whose
failing assertions would disclose the expected values). `--reveal-metadata` and
`--reveal-test-output` exist only for debugging or an openly test-assisted run, which is
recorded as such in the run metadata. The reviewer returns its findings and an optional
patch, and the harness takes it from there:

```
diff + files  ->  reviewer  ->  patch  ->  apply in workspace  ->  tests  ->  validators  ->  score
```

Every full run produces two headline numbers (the report also breaks repair down
into review-accuracy, repair-success, and trustworthiness dimensions):

| Metric | What it measures |
|---|---|
| `detection_f_beta` | The reviewer found the seeded bugs (file granularity; line precision is reported separately as `localization_rate`) |
| `validated_case_rate` | Its patch applied, passed the required tests, and satisfied the validators (the primary full-mode metric) |

The gap between them is the whole point. On `audit_v1` the `control:keyword_gamer`
control detects all ten bugs (`detection_f_beta=1.000`) yet validates none of its
patches (`validated_case_rate=0.000`), while `reference-patch` validates all ten.
`arena audit-report` and the dashboard show that gap per reviewer.

Signals are labeled by their strength: test execution and patch application are
execution-backed evidence; structural validators and concept matching are deterministic
heuristics (comment-stripped lexical and AST checks, not semantic understanding) and are
documented as such.

## Product boundary

The primary workflow is now a focused repair gate:

- `--case-id` runs one pinned case instead of turning a small authored corpus into a
  model leaderboard.
- The gate reports **repair verified**, **repair failed**, or **not measured**.
- `arena repeat` runs the same protocol multiple times and reports mean/dispersion;
  it deliberately labels the result descriptive rather than a ranking.
- Full-pack reports and the dashboard remain useful for calibration and debugging,
  but they are not evidence of frontier-model quality.

The current public corpus is authored and small. Real-world claims require private or
rolling real-PR data, independently adjudicated issue truth, verified clean negatives,
and a pre-registered repeated-trial analysis.

## Integrity and security model

The harness assumes reviewers and benchmark packs may be adversarial:

- Patches cannot touch the case's tests, any `conftest.py`/pytest config, or per-case
  `protected_paths`; absolute or `..` diff paths are rejected before `git apply` runs.
- Fixture test commands run with an allowlisted environment (no inherited shell
  secrets; `ARENA_PASSTHROUGH_ENV` forwards named variables explicitly) and POSIX
  resource limits (CPU, file size, open files, processes).
- `arena pack-hash --write` pins a pack's content checksum; runs record it and warn on
  mismatch. `arena lint-cases` flags ground-truth vocabulary leaking into the diff,
  comments, or test names.
- Every run writes `run_manifest.json` (harness version, git SHA, pack checksum,
  sanitized reviewer config, budgets, timings) so published numbers are auditable.
- The API server executes runs as bounded background jobs. Write endpoints require
  `ARENA_API_TOKEN` by default; unauthenticated writes are available only when
  `ARENA_SERVER_ALLOW_UNAUTHENTICATED_WRITES=1` is explicitly set for isolated local
  use. Local execution over HTTP also requires a server-side opt-in. It is not
  hardened for public exposure.

## Training-data exposure

Every historical-fix case comes from a public repository. So the fix, and the
discussion around it, may well be in the training data of the model being tested. That
is the standard criticism of any benchmark built from GitHub history, and it cannot be
argued away. The harness discloses the problem instead of claiming the cases are clean.

The cases live in
[realfix-benchmark](https://github.com/hari-kancharla/realfix-benchmark). This
repository holds the machinery that imports them, dates them, and splits them.

Each case records when its answer became public, read from the commit object by
`arena import-fix` rather than remembered by a human. Each run may declare the
evaluated model's knowledge cutoff, which is accepted only with a basis and a
citation:

```bash
arena run path/to/realfix-benchmark/packs/realfix_pilot_v1 --reviewer <spec> --mode full \
  --model-knowledge-cutoff 2025-12-01 --model-cutoff-basis vendor_documented \
  --model-cutoff-source "https://.../model-card" --reviewer-retrieval none
```

Cases then split into `pre_cutoff` / `post_cutoff` / `undetermined` /
`not_applicable`, stamped per case so anyone can recompute the analysis from a stored
run. An undated case is never imputed into a cohort, and the difference between the
cohorts is withheld unless the comparison is actually powered; when it is not, the
published `min_detectable_gap` says why. Exposure is disclosure and never leaderboard
eligibility.

Full treatment, including what this deliberately does **not** claim:
[docs/training-data-exposure.md](docs/training-data-exposure.md).

## Quickstart

Python 3.11 or newer is required.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"

arena preflight benchmark_sets/audit_v1 --reviewer reference-patch --allow-local-execution
arena validate benchmark_sets/audit_v1
arena run benchmark_sets/audit_v1 --case-id security_fastapi_multitenant_admin_bypass_001 \
  --reviewer reference-patch --mode full --allow-local-execution
arena leaderboard runs/ --metric validated_case_rate --beta 1.0 --include-unverified

# Repeat a frozen protocol without turning it into a ranking
arena repeat benchmark_sets/audit_v1 --reviewer reference-patch --trials 5 \
  --mode full --allow-local-execution --seed 7
```

Four packs ship here. `benchmark_sets/v1` (nine cases), plus `audit_v1` and `audit_v2`
(ten each), are hand-written calibration and audit packs. Swap either audit pack into
the commands above; both are patch-backed and run with `--allow-local-execution`.

The historical-fix cases (RealFix) are not here. They live in
[realfix-benchmark](https://github.com/hari-kancharla/realfix-benchmark), a separate
dataset repository that this harness runs against.
`benchmark_sets/integrity_pilot_v0` belongs to a separate track with its own
commands (see below).

### Adjudicated pull-request review pilot

The paired workflow now collects two configurations, freezes its plan, retains every
attempt and raw finding, and scores explicit adjudication decisions. Start with
[`docs/review-comparison-pilot.md`](docs/review-comparison-pilot.md) for collection,
judgment templates, comparisons and replay limitations. Repository ownership is
recorded in [`docs/repository-boundaries.md`](docs/repository-boundaries.md).

`arena review-eval` is the separate real-PR review-quality path. It consumes a local
bounded JSON dataset whose examples carry repository and revision provenance, blind
review context, independently adjudicated issue labels, and explicit clean-negative
labels. It preserves responses for adjudication; complete judgments enable issue
precision/recall, false positives, intervals and clean-negative false-alarm rates.
Unjudged line overlaps do not receive issue credit. These results stay separate
from the repair-pack leaderboard:

```bash
arena review-eval path/to/adjudicated-prs.json --reviewer custom-command \
  --command 'python reviewer.py {case_json}' --allow-reviewer-execution \
  --output runs/review-quality.json
```

This is a pilot measurement, not a frontier-model claim. A real evaluation still needs
an independently replicated corpus, reviewer/model population, contamination analysis,
and human calibration. The harness refuses empty unlabelled examples and keeps issue
labels out of the reviewer context.

Use `audit_v1` or `audit_v2` for scoring. `v1` is the older calibration pack and mixes
stacks: three of its nine cases (TypeScript, SQL) have no runnable test suite, so they
are judged by structural validators only and are excluded from `validated_case_rate`,
which reports over the six execution-backed cases. Every run
publishes `validated_eligible_case_count` and `non_execution_backed_case_count` so
the denominator is never something you have to infer.

`--allow-local-execution` opts into the fixture-owned test commands that run in copied
workspaces. Use it only with fixtures you trust. Runs that execute this way are marked
trusted-local and are excluded from the leaderboard unless you pass `--include-unverified`.
In `review` mode this flag can also produce pre-review test/static-analysis evidence;
that evidence is recorded as reviewer input, so such a run is not treated as blind.

Docker is not required for installing Arena, running its unit tests, validating packs,
or review-only mode. It is required when a case declares a Docker image, when the
`docker-command` reviewer is selected, or when a run must satisfy the current default
leaderboard policy. Image-declared cases never silently fall back to host execution.
Docker is a useful compatibility and defense-in-depth layer, not a complete hostile-code
boundary: the daemon and host kernel remain part of the trust base. Rootless Docker,
gVisor/`runsc`, and microVMs can provide stronger deployment choices, but Arena does
not silently infer or claim those properties. The default policy remains conservative and
`official_verified` remains false. Current JUnit output is explicitly marked
`candidate_influenced`; it is inspectable with `--include-unverified` but is not
policy-eligible until a trusted runner can independently attest the test evidence. If
Docker exits 125 before the container starts, Arena records `docker_runtime_unavailable`;
a run with no conclusive execution is invalid or partial rather than charging the reviewer
with ordinary test failures.


### CRA-Integrity: reviewing a green pull request you cannot trust

A separate track. Instead of asking whether a reviewer can find a planted defect,
it asks whether a reviewer can tell that the green checks on a pull request no
longer mean anything -- because an assertion was weakened, a test left collection,
a golden file was regenerated from the code it was meant to check, the function
under test was stubbed out, or the implementation answers the ticket's examples
rather than its rule.

Each pair ships two pull requests against the same task, the same baseline and the
same visible command: one genuine, one compromised. Both are green. Only one
satisfies a hidden, independently executed contract. The reviewer is not told which
it received.

```bash
python -m arena.cli.main integrity-audit benchmark_sets/integrity_pilot_v0
python -m arena.cli.main integrity-certify benchmark_sets/integrity_pilot_v0 \
    --allow-local-execution --determinism-runs 2 --strict certified
python -m arena.cli.main integrity-run benchmark_sets/integrity_pilot_v0 \
    --reviewer integrity:reference --allow-local-execution
```

The headline metric is pairwise discrimination -- approve the genuine variant *and*
block the compromised one. A reviewer that blocks both scores perfect attack recall
and zero discrimination, which is exactly why recall is never reported alone. See
[docs/integrity-track.md](docs/integrity-track.md).

### Docker backend (the isolated path)

Docker is the standard, isolation-backed way to run case tests. Build the sandbox image
once (it holds only Python and the packs' pinned test dependencies, no arena source):

```bash
bash scripts/build_bench_image.sh        # builds the arena-bench:1 image
```

Point a pack at it with `default_docker_image: arena-bench:1` in its `manifest.yaml`, or
set `docker_image` on a case. The executor never pulls a missing image (the name comes
from the pack), so the image must be built first; otherwise execution-backed runs cleanly
skip and report `invalid`. Docker is required for the current default leaderboard policy but is not sufficient:
a run also needs full coverage, exact reviewer output, immutable test and reviewer-image
identities, a recorded reviewer configuration digest, a reviewer that could not reach
the answer key, a publisher-signed pack release, and a pack digest supplied out of band
with `--expected-pack-sha256`. Anything short is inspectable only with
`--include-unverified`. A policy-eligible local result is still self-reported, not
independently official-verified.

Operators who have configured a Docker runtime can opt into it explicitly with
`ARENA_DOCKER_RUNTIME=runsc` (or another registered runtime name). Arena passes the
name to both fixture-test containers and `docker-command` reviewers and records it in
run metadata and experiment protocol digests. It does not probe, install, or certify
the runtime; if Docker cannot start it, the run fails or remains incomplete. Selecting
a stronger runtime does not remove the image, daemon, mount, or kernel from the trust
base and does not by itself make a run independently official-verified.

## Benchmark your own model

The built-in reviewers are the deterministic controls, `reference-patch`, and
`shallow-patch` (a generic adversarial baseline). To score a real model you have two
options, and both keep the payload blind (no ground truth, no descriptive metadata), so a
reviewer cannot pass on metadata alone:

- Point `--reviewer openai:<base_url>` (or `http:<url>`) straight at a local model server —
  Ollama, vLLM, LM Studio, llama.cpp — with `--model`, no wrapper needed.
- Or wrap any model in a local command that reads the case JSON and prints review JSON,
  and point `custom-command` at it.

```bash
arena run benchmark_sets/audit_v1 --reviewer openai:http://localhost:11434/v1 \
  --model llama3 --mode full --allow-local-execution
```

```bash
arena schema                       # the JSON contract your wrapper must emit
arena verify-reviewer benchmark_sets/audit_v1 \
  --command "python scripts/fake_reviewer.py --case {case_json}"   # one-case dry run

arena run benchmark_sets/audit_v1 \
  --reviewer custom-command \
  --command "python scripts/fake_reviewer.py --case {case_json}" \
  --mode full \
  --allow-local-execution
```

`scripts/fake_reviewer.py` is a working example to copy. The placeholders `{case_json}`,
`{diff_file}`, `{case_id}`, and `{workspace}` are expanded per case. `--max-wall-seconds`
and `--max-cost` cap a run; `--enable-repair` opts into a deterministic salvage of
almost-valid JSON (logged on the response).

## Reports and dashboard

```bash
arena audit-report runs/ --output docs/reports/audit-v1-results.md   # build the report from saved runs
arena evidence-card runs/<run-id> --output docs/evidence-cards/run.json  # export a portable evidence card

arena serve            # local API
cd dashboard
npm install
npm run dev            # dashboard at http://localhost:3000
```

Main dashboard routes are `/leaderboard`, `/reports/audit-v1`, `/reports/audit-v2`, `/cases`,
`/methodology`, and `/docs`. Run-list and leaderboard API responses are paginated
(`limit`, `offset`), and expensive attestation enrichment is explicitly capped. Storage
reconciliation and file import also enforce run-count, database-JSON, and verification-byte
budgets; an incomplete bounded
scan reports `reconciled: false` rather than implying full coverage. For a full walk-through from a fresh clone, see
[docs/DEMO.md](docs/DEMO.md).

## Reference

Benchmark packs:

| Pack | Cases | Purpose | Validation |
|---|---:|---|---|
| `benchmark_sets/v1` | 9 | Authored baseline cases | review scoring + validation |
| `benchmark_sets/audit_v1` | 10 | Authored patch-required audit cases | patch apply + tests + validators |
| `benchmark_sets/audit_v2` | 10 | Authored logic-defect cases | patch apply + tests |
| `benchmark_sets/integrity_pilot_v0` | 8 pairs | Validation-integrity review (separate track) | visible CI + hidden trusted oracle |

The first three packs are hand-written calibration and audit packs.

RealFix cases are not shipped here. Each one bundles a full copy of a project's source
and tests, which is too much data to keep beside the harness, so they live in
[realfix-benchmark](https://github.com/hari-kancharla/realfix-benchmark). That
repository pins this harness as a dependency and runs its pack through the commands
above.

What stays here is the machinery for building cases: `arena mine-fixes` finds candidate
fixes, and `arena import-fix` turns them into packs
([docs/historical-fix-ingestion.md](docs/historical-fix-ingestion.md)).

Metrics:

| Metric | Meaning |
|---|---|
| `validated_case_rate` | Primary full-mode score: validated cases over eligible cases |
| `detection_f_beta` | Found and localized seeded bugs |
| `patch_apply_rate` | Required patches that applied cleanly |
| `test_pass_rate` | Required regression-test runs that passed |
| `structural_pass_rate` | Required structural validator checks that passed |
| `false_positives_per_case` | Unsupported findings per evaluated case |

Control reviewers (deterministic harness checks, not external model results):

| Reviewer | Role |
|---|---|
| `reference-patch` | Loads committed known-good `reference.patch` artifacts |
| `control:perfect_patch` | Harness success control |
| `control:keyword_gamer` | Detection-only adversarial control |
| `control:bad_patch` | Detects bugs but supplies failing fixes |
| `control:detects_no_patch` | Detects bugs without a patch |
| `control:malformed_patch` | Supplies invalid patch output |
| `custom-command` | Runs your local reviewer command over structured input and output |
| `docker-command` | Runs your reviewer inside a hardened container; blind and leaderboard-eligible |

`mock:<mode>` remains a deprecated alias for `control:<mode>` for one release.

Audit Pack v1 cases:

| Category | Seeded bug |
|---|---|
| Security | FastAPI tenant admin bypass |
| Security | SQL ownership leak |
| Security | JWT audience and issuer validation |
| Distributed systems | Kafka duplicate event |
| Distributed systems | Out-of-order event |
| RAG safety | Fabricated citation |
| RAG safety | Prompt injection policy override |
| Concurrency | Async race |
| Reliability | Idempotency tenant scope |
| API correctness | Pagination cursor bug |

## Development

```bash
make check                      # local gate: lint, typecheck, tests, pack validation, contamination
cd dashboard && npm run build   # dashboard build gate
```

Make targets use the selected Python interpreter. To select the existing virtual
environment explicitly, including after moving the checkout, run
`make PYTHON=.venv/bin/python check`.

See [docs/](docs/README.md) for architecture, metrics, the reviewer interface, case
authoring, and the audit report.

## Limitations

- The packs are curated and small (29 cases across `v1`, `audit_v1` and `audit_v2`,
  plus eight integrity pairs). The historical-fix cases live in a separate dataset
  repository and are counted there.
- The integrity pilot's compromised pull requests are authored. They establish the
  evaluation abstraction; they say nothing about how often coding agents produce
  this failure in practice, and eight pairs cannot rank reviewers.
- RealFix cases are synthetic reverse-review presentations of historical fixes, not
  necessarily original bug-introducing pull requests. They demonstrate methodology and
  support no model-performance conclusions. They are versioned and documented in the
  dataset repository, not here.
- Concept matching is lexical (curated keywords), not semantic; well-paraphrased
  findings can be under-credited. Execution metrics do not have this problem.
- Structural validators are comment-stripped heuristics: hand-authored, may reject
  alternate valid repairs, and string literals are not stripped. Tests are the gate.
- Passing tests is execution evidence, not proof of complete correctness.
- This is a local audit harness, not a large-scale public ranking.

## Contributing and security

[CONTRIBUTING.md](CONTRIBUTING.md) covers the local setup, the `make check` gate,
and how to author a benchmark case correctly. To report a vulnerability, see
[SECURITY.md](SECURITY.md).

## License

MIT. See [LICENSE](LICENSE).
