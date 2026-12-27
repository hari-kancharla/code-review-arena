# Code Review Arena in Inspect, with a judge reliability study

Arena's hidden tests give a hard answer to "did this reviewer fix the bug?". That makes
them an answer key for checking how far an LLM judge can be trusted on the same question.

## What runs

1. `task.py`: an Inspect agent reviews each pull request with read, search, edit and
   run tools in a network-less container. Hidden tests score the final code.
2. `judge.py`: an Inspect task in which the judge is the model under test. It reads the
   diff, the code change and the report, and says whether the fix is correct and how sure
   it is. Each review is judged with the plain report, a padded report and a report with a
   false "all tests passed" claim.
3. `scanners.py`: Inspect Scout scanners over the review transcripts (claimed a check but
   never ran anything, overclaiming, failed tool calls).
4. `label_sheet.py`: a blind page for hand labels.
5. `analyze.py`: agreement and Cohen's kappa (with intervals resampled by bug case),
   calibration, verdict flips, and the Scout counts.

## Run

Needs Docker, Python 3.11+, the `realfix-benchmark` repository next to this one, and an
OpenAI-compatible model server such as Ollama.

```bash
pip install -e ".[dev]" inspect_ai==0.3.298 inspect_scout==0.7.2 openai
bash inspect_arena/run.sh qwen3.5:4b qwen3.5:9b
```

The arguments are the reviewer models. Set `JUDGE` to pick the judge model. Temporary
files go to `../tmp` (set `ARENA_TMPDIR` to change that), because Docker on macOS through
Colima only shares folders under your home directory.

Numbers from one full run are in [RESULTS.md](RESULTS.md).

## Limits

- 51 cases is small; intervals on kappa will be wide.
- Passing hidden tests is evidence that a fix is correct, not proof.
- The judge and reviewers are small open models. Results say nothing about larger ones.
