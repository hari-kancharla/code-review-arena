# Repository ownership check

Checked locally and against the three public GitHub `main` tips on 2026-10-18,
then rechecked on 2026-10-19 with local harness, dataset and study gates. The
behavioral study itself remains unrun; local tests are not reviewer observations.

| Repository | Owns | Reports belong here |
|---|---|---|
| `code-review-arena` | Harness, reviewer adapters, execution, scoring, comparisons, API/dashboard, small authored calibration packs | Harness verification, regression evidence, local comparison workflow reports |
| `realfix-benchmark` | Historical-fix dataset, pinned upstream source/tests, licensing, rebuild and admission evidence | Dataset admission and batch reports; evaluations must identify the pack and harness revisions |
| `validation-integrity` | Pre-registered study of how passing validation and claimed test provenance influence reviewer verdicts | Frozen protocols, case tiers, call ledger, study analysis and K3 report |

All three are separate Git roots with distinct remotes. No tracked symlinks or
submodules connect them. Both sibling repositories were clean at the initial
inspection; each now has separate local operational maintenance changes.
The real-PR pilot modifies the Arena harness only. Its downloaded PR corpus,
reconstructed reviews and local evaluation artifacts are under ignored `runs/`.
They are not RealFix cases or Validation Integrity study observations.

There is deliberate provenance reuse. Validation Integrity records seven twins
adapted from Arena's integrity pack and one historical-fix-derived twin. This is
appropriate reuse; it does not make those observations independent replications.
Arena's integrity track is a harness capability. The separate Validation Integrity
repository owns the frozen behavioral study, its treatment conditions and ledger.
The integrity eligibility fix belongs to the harness; it does not alter that study.

Maintenance and version boundaries:

1. RealFix's README and Batch 3 provenance notes now distinguish historical RealFix
   source/test snapshots from Arena's small authored calibration packs. Historical
   measurement tables were not rewritten.
2. RealFix pins Arena at `8194b1e462cf0c939e3aaaa2331d92ea78c23c1d` in
   `requirements-harness.txt`. A local harness correction does not update that
   dependency or refresh RealFix's published evidence. This pass tested both that
   pinned harness and the current local Arena against RealFix's pack and controls;
   it did not change the pin.
3. RealFix's old CI negative controls raised on external case IDs, yet the zero-repair
   assertion accepted those invalid runs. Its dataset-aware calibration controls now
   require complete, valid runs and retain every planned case. The correction lives
   in RealFix's scripts and CI, rather than copying its case data into Arena.

Published tips, rechecked 2026-10-19:

| GitHub repository | Published `main` |
|---|---|
| `hari-kancharla/code-review-arena` | `7414db3f119d8c1b9e265c02b2e398e87a871490` |
| `hari-kancharla/realfix-benchmark` | `e1535d5e7c5a5b7d064fa5e9d12e7b99f8044dd7` |
| `hari-kancharla/validation-integrity` | `1783d70b89a19f97a9d760d6445bf8656cbcda90` |

Arena's local base is `a95c890f39a24e981ddd02b442abb3c5bfbfc1c5` plus the owner's
existing changes. Local work and GitHub reports are therefore different snapshots.
Local maintenance also makes Arena's Make targets use an explicit Python interpreter
and adds its blind adjudication workbench. These are harness capabilities. The
workbench's captured data and calibration exports live in ignored `runs/`; they are
not RealFix cases or Validation Integrity observations.

RealFix's 25 cases reached the existing `verified` Docker certification level with
three determinism runs and a 25-mutant limit. There were viable mutants in 24 cases;
the remaining case relies on baseline-fails/reference-passes evidence. Both harness
versions repaired 25/25 reference cases and 0/25 for each of the four valid negative
controls. Each comment control must exit normally with a parsed JUnit report
containing real test failures and no collection errors; timeouts, output limits and
missing reports cannot pass this gate. All five planned controls and raw execution
outcomes remain in ignored `runs/`, including failed or unstarted controls.
Thirty-five script regressions now pass against both harness versions. Reference
repairs also require retained passing execution proof. RealFix owns the saved-control
verifier and its CI gate; Arena's offline pilot preview remains a harness feature.

RealFix rebuilds now generate into a sibling staging directory. `--check` verified
all 25 cases byte-for-byte, including permissions, against the committed pack. A
failed or different rebuild preserves the existing pack; candidate changes require
a separate output directory. Existing source snapshots and admission evidence were
not rewritten.

Validation Integrity's 195 harness tests, all six frozen hashes, the execution gate
over 98 twins, K1/K2/K3 payload gates and the frozen mechanism subset passed. Its
frozen protocols, linters, subset, cases and payloads remain unchanged. Operational
maintenance adds automatic frozen-file verification before runner setup, serialized
ledger updates and provenance from this study's own Git root. These changes are on
the separate `execution-safeguards` branch and do not change the design or collect
observations. The call ledger still
reports zero spent of 6000, with no recorded invocations.

Evidence-continuity features follow the same ownership boundaries. Arena owns
offline pilot recovery, with missing attempts retained as unavailable and no model
retries. RealFix owns the control plans and raw-artifact bindings identifying the
actual imported harness separately from its dataset revision. Validation Integrity
owns strict call-plan resume and read-only observation coverage. Its protocol,
payloads, observation schema and scientific decision criteria are unchanged.

Git integrity checks passed for all three repositories after backing up and removing
one Finder `.DS_Store` file from RealFix's Git refs directory. The existing commits,
branch tips and source files were preserved. No changes were pushed or deployed,
and no dataset cases were moved between repositories.
