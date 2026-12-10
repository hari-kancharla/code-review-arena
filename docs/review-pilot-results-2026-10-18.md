# Real-PR comparison pilot: local results, 2026-10-18

## What ran

The paired collection, saved-evidence validation, published-judgment import and
comparison commands ran locally on 20 original PRs from 20 repositories. They used
published finding records from ReviewBench revision
`12e9d1aadbe7ddf4a480c6bd4ffb6ae37c7bcb67`.

**This was a historical replay calibration. No fresh AI reviewer calls ran.**
Arena had no configured model endpoint/API key, the checked local model servers
were unavailable, and the installed reviewer CLI reported signed out. These
results must not be described as a new model benchmark or an independently
adjudicated review-quality experiment.

The PR selection was fixed before loading findings: smallest changed-line count,
unique repositories and at most ten changed files. The two replay producers are
the most represented recorded producers in that selection. This is a bounded
pipeline exercise, not a representative sample of developer workload.

Source: <https://github.com/review-bench/ReviewBench/tree/12e9d1aadbe7ddf4a480c6bd4ffb6ae37c7bcb67>.
The source license, raw published labels, pinned comparison metadata, available head
files and download hashes are retained locally beside the input dataset.

## Observed results

| Measurement | Baseline: recorded Sonnet 4.6 findings | Candidate: recorded GPT-4o findings |
|---|---:|---:|
| Planned PRs retained | 20 | 20 |
| Available reconstructed reviews | 11 | 8 |
| Unavailable results retained | 9 | 12 |
| Invalid responses | 0 | 0 |
| Finding records processed | 61 | 22 |
| Accepted by published judgments | 50 | 0 |
| Rejected by published judgments | 11 | 22 |
| Findings awaiting an imported judgment | 0 | 0 |
| Complete finding precision | not measured | not measured |
| Known-issue recall | not measured | not measured |
| Verified-clean-PR false-alarm rate | not measured | not measured |

The partial accepted-finding proportions are 50/61 and 0/22. These describe the
available published records only. Different coverage and incomplete source records
prevent interpreting those ratios as comparative model quality. They do not mean
that the candidate model found no bugs across all 20 PRs.

Unavailable reasons remain explicit:

| Reason | Baseline | Candidate |
|---|---:|---:|
| Context exceeds current file/total limits | 4 | 4 |
| Unsupported context paths | 4 | 4 |
| No published producer record for that input | 1 | 4 |

Examples with unsupported paths were retained as unavailable rather than having
files silently removed from a supposedly complete review. Missing producer records
were not converted into empty, successful reviews.

All 20 PR label sets remain uncertain: published finding judgments do not establish
a complete deduplicated issue inventory or independently verified clean PRs. There
are zero verified clean PRs in this replay. The comparison therefore reports
**inconclusive**, with all headline deltas withheld. It recommends no reviewer
switch. No repair tests ran, and no provider cost or original inference latency is
claimed. Fields required by the response schema but absent upstream, including
finding confidence, title and overall risk, are normalization placeholders, not
measured original model metadata; they do not award scoring credit.

## Inspect the local evidence

Paths below are relative to the repository root and are ignored runtime artifacts:

- `runs/real-pr-pilot-20261018/evaluation/index.html`: trial index.
- `runs/real-pr-pilot-20261018/evaluation/comparison-01.html`: readable comparison,
  all 20 PR rows, 83 expandable finding records, reasons and captured responses.
- `runs/real-pr-pilot-20261018/evaluation/plan.json`: frozen paired schedule.
- `runs/real-pr-pilot-20261018/evaluation/baseline-01.json` and `candidate-01.json`:
  immutable captured inputs/responses plus recomputed judgments and scores.
- `runs/real-pr-pilot-20261018/inputs-admitted/provenance.json`: source revision,
  downloads, hashes and limitations.
- `runs/real-pr-pilot-20261018/inputs-admitted/source/`: pinned downloaded records
  and the source license.

The initial data-preparation failure on unsupported paths is retained in the local
verification log. The admitted dataset explicitly records those contexts as
unavailable. The initial failed dashboard build was a sandbox worker-port denial;
the normal local production build subsequently passed with the required permission.

## Defects demonstrated before the change

Three regression tests failed against the original review-eval implementation:

1. An unrelated network-timeout complaint on the invoice-tax bug's line received
   issue precision 1.0 without a correctness judgment.
2. Full finding text was absent from the stored report.
3. A failed clean-PR review reduced the clean denominator from two to one.

The new implementation separates capture from adjudication, retains all attempted
and unavailable PRs, and withholds incomplete headline scores. Valid explicitly
adjudicated findings still receive the expected precision and recall. Duplicate
findings do not multiply issue credit; supported novel findings are not
mechanically classified as false positives.

## Review and verification

Independent review is complete with no remaining actionable findings. Corrections
covered JSON date round trips, internal content bindings, frozen-plan policy
checks, unique source-PR counting, F1=0, mutable configuration snapshots, and mixed
historical/new-capture presentation. The independent reviewer reran the focused
suite: **54 passed in 0.44 seconds**. It also checked the actual replay's retained
population and withheld headline scores without making model or network calls.

Verification logs and the pre-edit preservation snapshot are under
`.tmp/real-pr-pilot/20261018T201940Z/`. The final test results are recorded in
`verification.json` there.

## Remaining work for a fresh decision-quality pilot

Connect the two actual reviewer configurations, assemble independently checked PR
issue inventories and clean PRs, collect fresh responses, and adjudicate them under
the recorded rubric. Account access and human judgments are not fabricated by this
implementation. A null or inconclusive result remains a valid outcome.

Executable repair checks remain the existing repair gate. RealFix cases remain in
the RealFix repository. Validation Integrity's frozen study, protocol and call
ledger remain unchanged. See `repository-boundaries.md` for the ownership audit.
