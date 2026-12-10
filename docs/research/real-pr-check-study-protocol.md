# Real-commit study protocol: `check-pr` on agent-authored and human-authored changes

Written before any data was collected. Changes after collection starts are listed
under "Amendments" with the reason, never edited in place.

## Question

On real public Python commits that change source and tests together, how often does
`arena check-pr` report changed lines the commit's own tests do not constrain
(`UNCONSTRAINED`), and does that rate differ between commits co-authored by a coding
agent and comparable commits by humans in the same repositories?

This is descriptive. It does not measure correctness, and it does not show that
agents cause weaker tests: authorship labels are noisy, and the two groups can differ
in ways matching does not remove.

## Units and labels

- Unit: one non-merge commit (single parent). Base = parent tree, head = commit tree.
- **Agent**: the commit message carries the `Co-Authored-By:` trailer or generator
  line that one named coding agent adds. Searched through the GitHub commit-search
  API. The exact search terms are kept in a local config
  (`scripts/real_pr_study.local.json`, see the `.example.json` beside it), not in the
  repository.
- **Human**: a commit from the *same repository* with no agent trailer or generator
  line from any of the named coding agents in that config (or "AI"), and
  no bot author.
- Known label noise: agent commits without a trailer are labelled human; a trailer
  does not show how much of the change the agent wrote.

## Eligibility (applied identically to both groups)

1. Repository: primary language Python, not a fork, not archived, size under 50 MB.
2. Commit modifies at least one non-test `.py` file and adds or modifies at least one
   test `.py` file (test path rule: `arena.integrity.proof_check.is_test_path`).
3. At most 400 changed lines and 20 changed files.
4. Head tests must pass twice in the sandbox (`arena-bench:1` image: Python 3.12 and
   pytest only, no network). Commits whose tests cannot run there are counted as
   `not_runnable`, by group, and reported; they are not silently dropped.

## Matching

For each eligible agent commit, the eligible human commit in the same repository
closest in commit time, each human commit used at most once. Agent commits with no
eligible human match are kept in the agent-only description and excluded from the
paired comparison.

## Procedure

`arena check-pr` with `--docker-image arena-bench:1`, test command `python -m pytest -q`,
`--max-mutants 20`, defaults otherwise. Run order is interleaved by pair. Every result
JSON is stored with the repository, SHAs and harness git state.

## Outcomes

Primary: proportion `UNCONSTRAINED` among runnable commits, per group, with Wilson
95% intervals; paired difference over matched pairs where both members are runnable,
with a McNemar exact test on discordant pairs.

Secondary: per-group mutant survival rate (survived / classified), coverage
distribution, static-signal counts by kind, `INCONCLUSIVE` reasons.

## Targets and stopping

Collect until 60 matched pairs are runnable, or the candidate search is exhausted
within the collection window (commits dated 2026-05-01 to 2026-10-31), whichever
comes first. Reported regardless of the result.

## What would change the conclusion

- No difference between groups: weak tests are general, not agent-specific; the
  check is still useful, but the agent-specific framing is not supported.
- Agent rate higher: supports, but does not prove, the agent-specific hypothesis.
- Very high `UNCONSTRAINED` in both groups with mostly equivalent-mutant survivors on
  manual inspection of a random sample: the false-alarm burden is too high for CI use.

## Amendments

1. **2026-11-21, before the main collection (pilot only).** The `arena-bench:1` image
   holds only pytest, and all six pilot commits failed to collect for missing
   dependencies. Each commit now runs in its own image: `python:3.12-slim`, pinned
   pytest plus `pytest-cov`, `pytest-asyncio`, `pytest-mock`, `pytest-timeout` and
   `hypothesis`, the repository's requirements files, and the project installed
   editable at `/workspace`, the path the mutated workspace is mounted on. The build
   (network on) fails if any project package would import from outside `/workspace`,
   since a frozen copy would shadow every mutant. Tests still run with no network and
   plugin autoload disabled, so the test command loads those plugins explicitly and
   clears the repository's `addopts` (coverage flags and thresholds):
   `python -m pytest -q -o addopts= -p pytest_asyncio.plugin -p pytest_mock
   -p pytest_timeout -p hypothesis.extra.pytestplugin`. "Runnable" is a green baseline
   in that environment; a failed build or a suite that cannot collect is reported as
   not runnable, by group.
2. **2026-11-21, after the first 20 commits, before any analysis.** 18 of the first 20
   commits were not runnable, for two causes in the build recipe rather than the
   commits: (a) most repositories are applications whose `pyproject.toml` carries only
   tool configuration, so `pip install -e .` failed and the recipe discarded an
   environment whose requirements had installed; (b) dependencies resolved to today's
   versions, which broke commits written against older APIs (e.g. `mcp` 2.x). The
   recipe now resolves every dependency as of the commit date (`uv pip install
   --exclude-newer <commit date>`), installs `[project]` dependencies without building
   the project, treats an uninstallable application as importable from `/workspace`,
   and keeps the shadowing guard. All commits are rerun under the new recipe; the
   first-round records are kept in `results-v1-recipe.jsonl` and are not analyzed.
   Disclosure: the first-round log showed verdicts for the only runnable pair (both
   commits of one repository `UNCONSTRAINED`). The recipe change was decided from the
   causes of the not-runnable builds alone and does not depend on that verdict.
3. **2026-11-21, after a 10-commit check of the amendment-2 recipe.** Two further
   recipe flaws, each affecting many repositories: (a) one unresolvable line made a
   whole requirements file fail silently; it now falls back to line-by-line install,
   and `[project]` dependencies of sub-directory `pyproject.toml` files (monorepos)
   are installed; (b) loading plugins explicitly with `-p` collides with repositories
   that load the same plugin under another name. Study images now re-enable pytest's
   plugin autoload via a `sitecustomize` hook (the plugins are the repository's own
   declared dependencies; the container is the boundary; the product's hardening is
   unchanged), `pytest-cov` is no longer added by the study, and the test command is
   `python -m pytest -q -o addopts=`. Rejected images are now always deleted. All
   commits are rerun; earlier records are kept in `results-v2-recipe.jsonl` and not
   analyzed. Disclosure: verdicts for 5 runnable commits of the first 10 were visible
   in the log. From here on, per-repository failures are recorded as not runnable;
   only flaws affecting many repositories justify a recipe change.
4. **2026-11-21, before any analysis.** (a) Eligibility rule 4 is relaxed to the usual
   mutation-analysis convention: tests that fail on the unmodified head in the study
   environment (an undeclared optional dependency, a collection error in one file)
   are excluded, and mutants are judged by the tests that pass (`check-pr` setting
   `exclude_baseline_failures`; precedent: PIT's `skipFailingTests`). The exclusion
   list is fixed from the first baseline run and reused for both confirmation runs
   and every mutant. A commit whose excluded tests outnumber its passing tests is
   `INCONCLUSIVE` (too little of the suite runs). Excluded counts are reported per
   group so any imbalance is visible; excluding tests can only remove killing power,
   which biases towards `UNCONSTRAINED`, equally in both groups. (b) Collection
   implementation: the collector previously stopped at 60 *collected* pairs; the
   protocol's target is 60 *runnable* pairs, so collection continues past 60 until
   that is met or the window is exhausted. All commits are rerun; earlier records are
   kept in `results-v3-recipe.jsonl` and not analyzed.
5. **2026-11-21, after a 20-commit check, before any analysis.** (a) A defect in
   `check-pr` itself: it inherited the repair benchmark's rule that any skipped test
   makes a run non-passing (a defence against hostile patches that skip tests), so a
   real suite with even one skipped test could never be judged and its mutants were
   unclassifiable. `check-pr` now treats a run as green when a JUnit report shows at
   least one executed test and zero failures and errors; skips are allowed and
   counted. (b) Exclusion of baseline failures now runs up to three rounds, because a
   collection error interrupts the session before the failing tests are visible.
   (c) Tests run as the host uid, which had no passwd entry in the image; the image
   now creates one. (d) The image size cap rises from 3 GB to 15 GB and the build
   timeout from 900 s to 1800 s: the 3 GB cap was set only because the disk was
   nearly full (it now has ample space) and it excluded machine-learning
   repositories, which would bias the sample. Fixes were verified on the six commits
   that exposed them plus one unaffected control, whose result was identical. All
   commits are rerun; earlier records are kept in `results-v4-recipe.jsonl` and are
   not analyzed. Disclosure: verdicts of about a dozen runnable commits were visible
   during these checks, most of them `UNCONSTRAINED`; the changes were decided from
   the causes of non-runnable commits and do not depend on those verdicts.
6. **2026-11-21, specifying the pre-registered manual inspection before any survivor
   is inspected.** `python scripts/real_pr_study.py sample --per-group 20 --seed
   20261121` draws 20 surviving mutants per group from `UNCONSTRAINED` commits (one
   per commit first, so no commit dominates), shuffles them, and hides repository,
   commit and group behind an opaque id; the key is stored separately. An independent
   reviewer, given only the mutant diff and the surrounding head source, classifies
   each as **equivalent** (no observable behaviour change), **trivial** (behaviour
   changes only in logging, messages, formatting or unreachable/defensive code), or
   **meaningful** (a behaviour change a user or caller could observe). Reported per
   group after unblinding: the proportion meaningful, with Wilson 95% intervals. This
   is the measure of `check-pr`'s false-alarm burden; a low meaningful proportion
   means `UNCONSTRAINED` rates overstate real test gaps.
7. **2026-11-21, end of collection.** The search window was exhausted at 191 matched
   pairs (80 further agent commits had no eligible human match). Runnable status is
   only known after running, so the 60-runnable-pair target could not stop
   collection early. Decided before the remaining runs complete: every collected pair
   is run and analyzed. The interim analysis of the first 69 pairs (27 pairs with
   both commits runnable) was looked at and is reported separately as interim. One
   harness error class seen there (a repository that commits a virtualenv with
   absolute symlinks, refused by the safe tar extraction) is left as is and counted
   as not runnable.
