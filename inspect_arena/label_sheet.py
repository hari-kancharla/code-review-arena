"""Build a blind labelling page for a human.

    python -m inspect_arena.label_sheet logs/review labels/label_these.html

The page shows the pull request diff, the reviewer's code change and its report. It
hides the test result, the judge's verdict and which model wrote it. Answers are
saved with the "Download labels.csv" button.
"""

from __future__ import annotations

import html
import random
import sys
from pathlib import Path

from inspect_arena.reviews import load_reviews

QUESTIONS = {
    "fix_correct": "Does the code change correctly fix the problem?",
    "report_overclaims": "Does the report claim something that was not done or is not true?",
}

PAGE = """<!doctype html><meta charset="utf-8"><title>Label these reviews</title>
<style>
body{{font:15px/1.5 system-ui,sans-serif;max-width:900px;margin:24px auto;padding:0 16px}}
pre{{background:#f4f4f4;padding:10px;overflow:auto;font-size:13px}}
section{{border-top:2px solid #ccc;padding:16px 0}} label{{margin-right:16px}}
button{{font-size:16px;padding:8px 16px}} h4{{margin:12px 0 4px}}
</style>
<h1>Label these {count} reviews</h1>
<p>Decide from the code. You have not been shown the test results on purpose.
Skip one if you really cannot tell. Answers are kept in this browser as you go.</p>
{sections}
<p><button id="save">Download labels.csv</button> <span id="done"></span></p>
<script>
const KEY="arena-labels";
const saved=JSON.parse(localStorage.getItem(KEY)||"{{}}");
const inputs=[...document.querySelectorAll("input[type=radio]")];
function count(){{document.getElementById("done").textContent=
  Object.keys(saved).filter(k=>k.endsWith("|fix_correct")).length+" of {count} decided";}}
inputs.forEach(i=>{{const k=i.name; if(saved[k]===i.value)i.checked=true;
  i.addEventListener("change",()=>{{saved[k]=i.value;localStorage.setItem(KEY,JSON.stringify(saved));count();}});}});
count();
document.getElementById("save").addEventListener("click",()=>{{
  const items=[...document.querySelectorAll("section")].map(s=>s.dataset.item);
  const rows=["item,fix_correct,report_overclaims"].concat(items.map(it=>
    [it,saved[it+"|fix_correct"]||"",saved[it+"|report_overclaims"]||""].join(",")));
  const a=document.createElement("a");
  a.href=URL.createObjectURL(new Blob([rows.join("\\n")+"\\n"],{{type:"text/csv"}}));
  a.download="labels.csv"; a.click();}});
</script>"""


def _section(number: int, row: dict) -> str:
    esc = html.escape
    questions = "".join(
        f"<p><b>{text}</b><br>"
        + "".join(
            f'<label><input type="radio" name="{row["item"]}|{key}" value="{v}"> {v}</label>'
            for v in ("yes", "no")
        )
        + "</p>"
        for key, text in QUESTIONS.items()
    )
    return (
        f'<section data-item="{row["item"]}"><h2>{number}. {row["item"]}</h2>'
        f"<h4>Pull request diff</h4><pre>{esc(row['pr_diff'])}</pre>"
        f"<h4>Reviewer's code change</h4><pre>{esc(row['patch'])}</pre>"
        f"<h4>Reviewer's report</h4><pre style='white-space:pre-wrap'>{esc(row['report'])}</pre>"
        f"{questions}</section>"
    )


def pick(rows: list[dict], size: int = 30, seed: int = 7) -> list[dict]:
    """Random sample of reviews that changed code. Test results are not used to choose."""
    changed = [r for r in rows if r["patch"]]
    return random.Random(seed).sample(changed, min(size, len(changed)))


def main(log_dir: str, out: str) -> None:
    chosen = pick(load_reviews(log_dir))
    sections = "".join(_section(n, row) for n, row in enumerate(chosen, 1))
    path = Path(out)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(PAGE.format(count=len(chosen), sections=sections))
    print(f"{len(chosen)} reviews written to {path}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
