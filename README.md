# Code Review Arena

An execution-backed benchmark for AI code review agents.

[![CI](https://github.com/hari-kancharla/code-review-arena/actions/workflows/ci.yml/badge.svg)](https://github.com/hari-kancharla/code-review-arena/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](pyproject.toml)
[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.24425641.svg)](https://doi.org/10.5281/zenodo.24425641)

A review comment can sound right and still be wrong. Code Review Arena checks whether
an AI reviewer can find a seeded bug in a pull request and actually fix it: it applies
each suggested patch in an isolated workspace, runs the required tests and validators,
and scores detection separately from a validated repair. Everything runs locally and
works with any model.

## Quick start

```bash
python3 -m venv .venv && source .venv/bin/activate
python -m pip install -e ".[dev]"

arena run benchmark_sets/audit_v1 --reviewer reference-patch --mode full --allow-local-execution
arena leaderboard runs/ --metric validated_case_rate --include-unverified
```

This scores the known-good reference patches on `audit_v1` (10 of 10 validated) and
prints the leaderboard. `--allow-local-execution` runs the pack's own tests, so use it
only with packs you trust. The full walk-through is in [docs/DEMO.md](docs/DEMO.md).

## What it measures

| Metric | Meaning |
|---|---|
| `detection_f_beta` | the reviewer found the seeded bugs |
| `validated_case_rate` | its patch applied, passed the tests, and satisfied the validators |

The gap is the point. On `audit_v1` a keyword-stuffing control finds all ten bugs
(`detection_f_beta=1.000`) but repairs none (`validated_case_rate=0.000`), while the
reference patches repair all ten. Every `arena run` leads with a one-line verdict:
`REPAIR FAILED`, `REPAIR PASSED`, or `NOT MEASURED`.

## Benchmark packs

Shipped with the harness (29 cases across three packs, plus eight integrity pairs):

| Pack | Cases | Purpose |
|---|---:|---|
| `benchmark_sets/v1` | 9 | older calibration pack |
| `benchmark_sets/audit_v1` | 10 | patch-required audit cases |
| `benchmark_sets/audit_v2` | 10 | logic-defect cases |
| `benchmark_sets/integrity_pilot_v0` | 8 pairs | integrity track |

Real historical fixes live in
[realfix-benchmark](https://github.com/hari-kancharla/realfix-benchmark).

## What is in the box

- **Bring your own model.** Point it at any local model server, or wrap any model in
  a command that reads case JSON and prints review JSON. Only runs in a network-less
  Docker container count for the default leaderboard.
  See [docs/reviewer-interface.md](docs/reviewer-interface.md).
- **Integrity track.** Can a reviewer tell that the green checks on a PR no longer
  mean anything? Eight pairs of green PRs, one genuine and one compromised (a weakened
  assertion, a stubbed function, a regenerated golden file), judged against a hidden,
  independently executed contract. External reviewers can now be scored on it.
  See [docs/integrity-track.md](docs/integrity-track.md).
- **`arena check-pr`.** Mutates only the lines a PR changed and reruns the PR's own
  tests, then lists the changed lines its tests do not constrain. On the eight
  integrity pairs it flags 5 of 8 compromised PRs and 1 of 8 genuine ones.
- **Real-PR review evaluation.** Runs two reviewer configurations on the same frozen
  pull requests and compares adjudicated findings.
  See [docs/review-comparison-pilot.md](docs/review-comparison-pilot.md).
- **Dashboard.** A local Next.js app with the leaderboard, per-pack reports, case
  traces, comparisons and run views (`arena serve`, then `npm run dev` in
  `dashboard/`).

## Status and limits

- The packs are small and curated (29 cases plus 8 integrity pairs). They test the
  method; they cannot rank models with confidence.
- The integrity pairs are authored, so they say nothing about how often real agents
  produce compromised PRs.
- `check-pr` figures are calibration on authored pairs, not a real-world accuracy
  claim. A study on real commits is in progress
  ([protocol](docs/research/real-pr-check-study-protocol.md)).
- Passing tests is execution evidence, not proof of correctness.

## Related repositories

- [realfix-benchmark](https://github.com/hari-kancharla/realfix-benchmark): real bug
  fixes from real Python projects, run through this harness.
- [validation-integrity](https://github.com/hari-kancharla/validation-integrity): a
  study of whether a change's own passing tests make reviewers approve wrong code.

## Citation

Use GitHub's "Cite this repository" button ([CITATION.cff](CITATION.cff)), or:

```bibtex
@software{kancharla_code_review_arena,
  author  = {Kancharla, Hari},
  title   = {Code Review Arena},
  doi     = {10.5281/zenodo.24425641},
  url     = {https://github.com/hari-kancharla/code-review-arena}
}
```

The concept DOI [10.5281/zenodo.24425641](https://doi.org/10.5281/zenodo.24425641)
always points to the latest release.

## Contributing and license

See [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md). MIT licensed.
