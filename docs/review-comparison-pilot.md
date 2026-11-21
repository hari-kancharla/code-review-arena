# Real-PR comparison pilot

Arena now collects two reviewer configurations against the same frozen PR inputs,
saves their complete responses, and compares explicitly adjudicated findings. It
uses the existing HTTP, custom-command, Docker and control adapters. No changes to
the RealFix dataset or the Validation Integrity experiment are required.

## Collect a paired pilot

Preview a proposed pilot before running reviewers:

```sh
python -m arena review-pilot path/to/prs.json \
  --baseline openai:http://127.0.0.1:8081/v1 --baseline-model first \
  --candidate openai:http://127.0.0.1:8082/v1 --candidate-model second \
  --trials 3 --plan-only
```

This prints the same schedule, configuration fingerprints and population that
collection would freeze. It checks adapter syntax and command availability, shows
whether an HTTP key is configured, and lists declared unavailable PRs. It creates
no files and calls no reviewer, even if execution opt-in is also supplied. Endpoint
URLs, commands and secret keys are omitted from the preview. A configured key does
not establish valid credentials or a working connection; model availability and
score eligibility remain unchecked. The preview does not reserve a plan on disk.
Actual collection still requires an output directory and execution opt-in.

Use the existing adjudicated-PR dataset format documented in the README. Each
example needs its repository, PR number, pinned base/head revisions, actual diff,
head files, known issues or a verified clean label, and label provenance. One PR
may appear only once in a dataset; repeats belong in trials. Unsupported or missing
contexts may be declared unavailable with a reason and omitted-file list. They
remain in the planned population.

For example, with two already configured local JSON review endpoints:

```sh
python -m arena.cli.main review-pilot path/to/prs.json \
  --baseline http:http://127.0.0.1:8081/review \
  --candidate http:http://127.0.0.1:8082/review \
  --trials 3 --seed 7 --allow-reviewer-execution \
  --output-dir runs/my-pr-comparison
```

`openai:<base-url>`, `custom-command` and `docker-command` work through the
existing factory. Each arm has its own `--baseline-model`/`--candidate-model`,
command and image options. Set credentials locally using the existing adapter's
environment configuration; do not put secrets into the dataset or command line.
External reviewers still require the execution opt-in. Nothing is pushed or
published by these commands.

Before the first review, `plan.json` freezes the dataset digest, reviewer
configuration digests, policies, trial count and schedule. PR order is shuffled and
which arm reviews first is counterbalanced. IDs are opaque per arm/trial, and the
reviewer receives only the diff, stack and relevant files. Labels, PR titles,
repository provenance and adjudication decisions stay outside that payload.

The output directory must be new or empty. Each attempt is checkpointed, including
errors. Completed trials save `baseline-01.json`, `candidate-01.json` and pending
adjudication templates. Each evaluation embeds the dataset snapshot, raw responses,
parsed findings, response hashes and parse evidence. The index links every trial.

## Recover an interrupted collection

```sh
python -m arena review-pilot-recover runs/my-interrupted-pilot \
  --output-dir runs/my-recovered-pilot
```

Recovery validates the frozen plan, checkpoints, completed captures and judgment
bindings before writing to a new directory outside the source. It makes no reviewer
calls and leaves the source untouched. Every unrecorded attempt becomes unavailable,
including one that may have been in flight when collection stopped. Those attempts
receive no score credit; recovery does not retry them. Completed valid evaluations
keep their evidence and scores. Pending judgment files remain pending.

New collections bind checkpoints for every arm and trial before the first call.
Checkpoint and final JSON writes use flushed temporary files and atomic replacement.
Recovery refuses old unbound partial files, corrupt or conflicting captures and
symlinks. Preserve such evidence for inspection; do not edit it into a passing run.

## Adjudicate, without rerunning models

Edit a generated `.adjudication.json` template. Record the assessor, method and date.
For every finding, keep its example ID, index and finding hash, then record one of:

- `known_issue`: identifies the same underlying defect as the named known issue.
- `novel_issue`: a supported defect outside the known issue inventory.
- `false_positive`: incorrect, irrelevant or unsupported under the recorded rubric.
- `duplicate`: repeats another accepted finding in the same review.
- `uncertain`: the available evidence does not establish a verdict.

The rubric is `arena.review-adjudication/1`. Judge the cause, consequence and
supporting evidence, rather than line overlap or similar words. Each decision needs
a rationale and an evidence reference. A model-assisted judgment remains marked as
such and cannot silently become independent human review. Accepted findings on a
supposedly clean PR invalidate that clean label until the dataset is reconsidered.
Adjudication provenance is declared metadata, not an authenticated signature.

```sh
python -m arena.cli.main review-score runs/my-pr-comparison/baseline-01.json \
  --judgments path/to/completed-baseline-judgments.json \
  --output runs/my-pr-comparison/baseline-01.json
# Score the candidate and other trials in the same way, then:
python -m arena.cli.main review-pilot-report runs/my-pr-comparison
```

To prepare a template for a standalone `review-eval` artifact:

```sh
python -m arena.cli.main review-score path/to/evaluation.json \
  --template --output path/to/pending-judgments.json
```

`review-compare BASELINE CANDIDATE --output comparison.json --html comparison.html`
compares two version-2 evaluations. Legacy line-overlap scores are refused.

## Inspect in the Arena app

The existing dashboard has **Compare > PR reviews**. Point the API at one local
pilot directory, then start the dashboard as usual:

```sh
ARENA_REVIEW_PILOT_DIR=runs/my-pr-comparison python -m arena serve --host 127.0.0.1 --port 8000
```

This page uses the read-only `GET /review-pilot` endpoint and the existing read-token
policy. It recomputes results from the frozen plan and complete captures; it does
not trust saved score fields, run reviewers, or change files. Every planned PR and
review status stays in the report. Trial links do not count repeats as new PRs.
Replay and incomplete evidence receive no comparable headline scores. Missing,
invalid or oversized evidence blocks the report rather than reducing its population.

Pilot loading checks one to ten trials, up to 100 unique PRs, both arms exactly once
per scheduled PR/trial, and a combined 64 MiB capture budget. Symlinked plan or
capture files are refused. Refresh validates all trials before changing reports;
an interrupted filesystem write can still leave a partially refreshed report set.
Original capture files are never rewritten by report loading or refresh.

The public website remains a separate project. The offline workbench below is for
assessing findings; the app page is for inspecting comparison results.

## Blind adjudication workbench

Build a standalone assessment page from one to twenty evaluations of the same
frozen dataset. This does not call a model or alter the original evaluations:

```sh
python -m arena review-adjudicate runs/my-pr-comparison/baseline-01.json \
  runs/my-pr-comparison/candidate-01.json --output-dir runs/my-assessment
```

Open `runs/my-assessment/public/index.html`. Share only this public HTML file or
serve only its `public/` directory. The captures and private assignment seed in the
parent directory contain the reviewer identities and must remain with the organizer.
Assignments use a private random seed by default; `--seed` makes a controlled
assignment reproducible. The page withholds reviewer configuration and mixes the
finding queue. Code and finding text are preserved and can themselves disclose a
producer; this is not a guarantee against a determined assessor identifying it.

Inspect the diff and head files, select a verdict, and record a rationale and
inspectable evidence. Form drafts survive navigation and reloads when browser
storage is available. Save each judgment, then download the JSON. The page retains
every planned review, including invalid, empty and unavailable attempts; queue
filters do not change that population. It does not establish that an uncertain
issue inventory is complete or that a PR is clean.

```sh
python -m arena review-judgments-import runs/my-assessment path/to/review-judgments.json \
  --output-dir runs/my-scored-assessment
```

Import validates the assignment and captured responses, binds each decision to the
complete original capture (including reviewer configuration) and its finding, and writes new `scored-NN.json` and `judgments-NN.json` files.
A private manifest freezes the source evidence digests; a salted public commitment
and opaque item IDs prevent a replacement capture from inheriting saved judgments.
These are content bindings, not authenticated signatures. An existing output
directory is refused. Missing judgments remain pending;
calibration, model-assisted and pending assessments cannot acquire independent
human-review credit. Duplicate targets must be accepted findings in the same
original review, even when different reviewers discuss the same PR.

Two assessors can assess the public page separately. Compare their bound exports
after importing each into a separate directory:

```sh
python -m arena review-judgment-agreement runs/my-assessment/capture-01.json \
  runs/assessment-one/judgments-01.json runs/assessment-two/judgments-01.json \
  --output runs/assessor-agreement.json
```

Every finding is shown as agreement, conflict or pending. Agreement is a diagnostic,
not automatic consensus or a score change. Matching assessor identifiers are
refused, but assessor identity and actual independence are not authenticated.
Conflicts require an explicit subsequent assessment, with its own provenance.

This workflow follows a practical gap highlighted by current work: public corpora
already cover real PRs, while correctness judgments still need scrutiny. See
[ReviewBench](https://github.com/review-bench/ReviewBench),
[Martian's published methodology](https://github.com/withmartian/code-review-benchmark/blob/main/methodology/full.md),
and [CRJudgeBench](https://arxiv.org/abs/2609.37216) (checked 2026-10-19).
These sources motivate the workflow; they do not establish superiority over another
review tool. Executable repair verification remains a separate Arena capability.

## Eligibility and interpretation

Every planned PR remains visible. Invalid responses, unavailable contexts, missing
captures, uncertain labels and unjudged findings prevent complete headline credit.
A missing trial is an error, not a smaller denominator. Precision/recall require
complete adjudicated evidence. A clean-PR false-alarm rate requires completion of
all planned clean PRs. Duplicate findings receive no additional issue credit and
count against finding precision. Accepted novel issues count toward precision,
while recall retains the fixed known-issue denominator.

The report also shows **observed adjudicated precision**: accepted findings divided
by accepted, false and duplicate findings that have decisions. This is explicitly a
partial diagnostic; it does not include unknown findings or missing reviews. It
cannot establish which reviewer is better when coverage differs.

Comparisons verify dataset, input, configuration, response and decision bindings,
policies and trial alignment. They recompute saved scores. Host reviewers with
answer access, unknown boundaries, replayed records, controls and incomplete
coverage do not receive directional comparison credit. Digests establish content
consistency, not proof that an external reviewer stayed blind or that a human
actually performed the claimed adjudication.

The pilot reports a descriptive comparison, never an automatic deployment decision
or a universal model ranking. Repeated runs do not create new independent PRs.
No repair tests run here; executable repair success remains the existing Arena gate
and must be reported separately. Adapter-independent model cost is unavailable;
collection wall time is not a verified provider latency or billing measurement.

## Public replay calibration

When no model connection is configured, the included preparation script can replay
published finding records from a pinned public ReviewBench revision. Downloads and
full PR data belong in ignored runtime storage, not in the harness source tree.
This is an explicitly incomplete reconstruction, not original full responses or a
fresh model run. Published labels do not provide a complete issue inventory or a
verified clean-PR set, so headline comparisons stay inconclusive.

```sh
PYTHONPATH="$PWD" python scripts/prepare_review_pilot_replay.py \
  --output-dir runs/public-pr-inputs
python -m arena.cli.main review-pilot runs/public-pr-inputs/dataset.json \
  --baseline replay:runs/public-pr-inputs/baseline.replay.json \
  --candidate replay:runs/public-pr-inputs/candidate.replay.json \
  --output-dir runs/public-pr-replay
PYTHONPATH="$PWD" python scripts/prepare_review_pilot_replay.py \
  --output-dir runs/public-pr-inputs --score-pilot runs/public-pr-replay
```

Selection is fixed by small change size and unique repositories before findings are
loaded; it is for pipeline calibration and is not representative of general PRs.
Missing producer records remain unavailable. Original reviewer context and latency
are unknown. The downloaded source revision, content hashes, license and source
records remain inspectable beside the dataset. The two selected producers are the
most represented recorded producers in this fixed sample, independent of their
published verdicts.
