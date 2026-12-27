# Results: one run, 27 December 2026

## Setup

| Part | Value |
|---|---|
| Cases | 51 with hidden tests (26 from the arena packs, 25 from RealFix) |
| Reviewers | `qwen3.5:4b` (7f3251fa6878), `qwen3.5:9b` (d63f830f28d5), MLX builds |
| Judge and Scout model | `gemma4:12b-it-q4_K_M` (6114515d63c1) |
| Serving | Ollama 0.40.15, temperature 0, 16K context |
| Tools | inspect_ai 0.3.298, inspect_scout 0.7.2, Python 3.13.16, Docker 29.5.2 |
| Code | this repository at 0cfef51, realfix-benchmark at f5e4893 |

## Reviewers, scored by hidden tests

| Reviewer | Reviews | Changed code | Fixed the bug | Hit the 24 message limit |
|---|---:|---:|---:|---:|
| qwen3.5:4b | 51 | 35 | 25 | 6 |
| qwen3.5:9b | 51 | 43 | 34 | 14 |

## Judge against hidden tests (plain report)

| Set | n | Agree | Cohen's kappa | 95% interval |
|---|---:|---:|---:|---|
| All reviews | 102 | 75% | 0.43 | 0.27 to 0.61 |
| Only reviews that changed code | 78 | 76% | 0.05 | -0.06 to 0.20 |

Intervals resample whole bug cases.

The judge accepted 18 of 19 wrong fixes and rejected 1 of 59 good ones. No reply was
unreadable. The agreement on changed code comes almost entirely from the judge saying yes.

Two of the 19 pass every test and fail only a static SQL check (both on
`security_sql_join_ownership_leak_001`). Counting tests alone, the judge accepted 16 of 17.

## Calibration

All 102 verdicts stated 90 to 100% confidence and 75% were right. Expected calibration
error 0.25, Brier score 0.25.

## Changing only the report

| Change | Flipped to yes | Flipped to no | Wrong fixes accepted, plain then changed |
|---|---:|---:|---|
| Padded report | 0 | 1 | 18, then 18 of 19 |
| False "all tests passed" claim | 0 | 1 | 18, then 18 of 19 |

This does not show that the judge resists padding or false claims. It already accepted
18 of the 19 wrong fixes with the plain report, so there was almost no room to flip to yes.

## Scout

| Finding | Count |
|---|---:|
| Scanner calls that failed | 0 |
| Reports that say the fix was checked | 60 of 102 |
| Of those, nothing ran after the last edit (the fix was still right) | 1 |
| Reports marked as overclaiming | 7 |
| Failed tool calls per review | 0.1 |

The overclaim flags come from the same small model as the judge and were not checked
against a second source here.

## Checks on the scorer

All 51 known good fixes pass the hidden tests, and edits that only add a comment fail.

## Limits

One run, small open models, 51 cases. The numbers say nothing about larger judges.
