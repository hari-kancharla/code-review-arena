#!/usr/bin/env python3
"""Real-commit study for ``arena check-pr``.

Protocol: docs/research/real-pr-check-study-protocol.md.


    python scripts/real_pr_study.py collect --out runs/real-pr-study --target 60
    python scripts/real_pr_study.py run     --out runs/real-pr-study
    python scripts/real_pr_study.py analyze --out runs/real-pr-study

``collect`` uses the authenticated ``gh`` CLI (GitHub API) and writes
``candidates.json``. ``run`` clones each repository without blobs, exports the base
and head trees, and runs ``check_pr`` inside the ``arena-bench:1`` Docker image (no
network, no capabilities); public code is never executed on the host. Every result
is appended to ``results.jsonl`` so a run can be resumed. ``analyze`` prints the
pre-registered outcomes.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from arena.integrity.proof_check import CheckSettings, check_pr, is_test_path  # noqa: E402

CONFIG_PATH = Path(__file__).with_name("real_pr_study.local.json")
CONFIG_EXAMPLE = Path(__file__).with_name("real_pr_study.example.json")
_TERMS: dict[str, object] | None = None


def _terms() -> dict[str, object]:
    """Agent search terms, read from a local config that is not committed.

    The study labels commits by the trailers that named coding agents add. Those names
    live in ``scripts/real_pr_study.local.json`` (see the ``.example.json`` beside it)
    so they are kept out of the repository.
    """
    global _TERMS
    if _TERMS is None:
        if not CONFIG_PATH.is_file():
            raise SystemExit(
                f"missing {CONFIG_PATH.name}: copy {CONFIG_EXAMPLE.name} and fill in the "
                "named coding agents the study searches for"
            )
        raw = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        _TERMS = {
            "agent_query": raw["agent_query"],
            "agent": re.compile(raw["agent_pattern"], re.IGNORECASE),
            "markers": re.compile(raw["agent_markers_pattern"], re.IGNORECASE),
            "broad_markers": re.compile(raw["broad_markers_pattern"], re.IGNORECASE),
        }
    return _TERMS


def _weekly_windows(start: str = "2026-05-01", end: str = "2026-10-31") -> list[tuple[str, str]]:
    """Week-sized search windows over the protocol's collection period.

    The search API returns at most 1000 results per query, so the period is split
    finely; the period itself is the one fixed in the protocol.
    """
    from datetime import date, timedelta

    first, last = date.fromisoformat(start), date.fromisoformat(end)
    windows = []
    while first <= last:
        stop = min(first + timedelta(days=6), last)
        windows.append((first.isoformat(), stop.isoformat()))
        first = stop + timedelta(days=1)
    return windows


WINDOWS = _weekly_windows()
MAX_LINES, MAX_FILES, MAX_REPO_KB = 400, 20, 50_000
IMAGE = "arena-bench:1"
STUDY_PYTEST = "pytest==9.0.3 pytest-asyncio pytest-mock pytest-timeout hypothesis"
BUILD_TIMEOUT = 1800
# The harness disables pytest plugin autoload (hardening against plugins planted by a
# candidate patch). Forcing plugins with -p instead collides with repositories that
# load the same plugin under another name ("Plugin already registered under a
# different name"), so study images re-enable autoload with a sitecustomize hook: the
# plugins present are the repository's own declared dependencies, whose code runs in
# the container anyway, and the container is the boundary. The product is unchanged.
# The repository's addopts (coverage thresholds, xdist flags) are still cleared.
# Protocol amendment 3.
STUDY_TEST_COMMAND = "python -m pytest -q -o addopts="
MAX_IMAGE_BYTES = 15 * 1024**3  # 4 concurrent builds; disk had 184 GB free at amendment 5

# The project is installed EDITABLE at /workspace, the path the executor mounts the
# (mutated) workspace on. A normal install would freeze a copy of the source into
# site-packages, the tests would import that copy instead of the mutant, every mutant
# would survive, and the check would falsely flag every commit. The final RUN refuses
# to produce an image unless the editable location really is /workspace.
DOCKERFILE = """\
FROM python:3.12-slim
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends git build-essential \\
    >/dev/null && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir -q uv {pytest}
# Tests run as the host user (the executor passes --user uid:gid); give that uid a
# passwd entry so code calling getpass/pwd does not crash. Protocol amendment 5.
ARG HOST_UID=1000
ARG HOST_GID=1000
RUN (getent group "$HOST_GID" >/dev/null || groupadd -g "$HOST_GID" study) \\
    && (getent passwd "$HOST_UID" >/dev/null \\
        || useradd -u "$HOST_UID" -g "$HOST_GID" -M -d /tmp -s /bin/sh study)
COPY head /workspace
WORKDIR /workspace
# Dependencies are resolved as of the commit date (uv --exclude-newer), so a commit is
# tested against the library versions it was written for, not today's. An application
# that is not an installable package is fine: python -m pytest imports it from
# /workspace. Protocol amendment 2.
ARG CUTOFF
RUN U="uv pip install --system -q --exclude-newer $CUTOFF"; \\
    for f in requirements.txt requirements-dev.txt requirements-test.txt \\
             requirements/dev.txt requirements/test.txt requirements/base.txt; do \\
      if [ -f "$f" ]; then $U -r "$f" || {{ echo "STUDY: requirements $f failed as a whole; \\
        installing line by line"; grep -vE '^[[:space:]]*(#|-|$)' "$f" | sed 's/[[:space:]]#.*//' \\
        | while read -r req; do $U "$req" >/dev/null 2>&1 || echo "STUDY: skipped $req"; done; }}; \\
      fi; done; \\
    for sub in $(find . -mindepth 2 -maxdepth 3 -name pyproject.toml -not -path "*/node_modules/*" \\
                 -not -path "*/.venv/*" | sort); do \\
      if grep -qsE '^\\[project\\]' "$sub"; then $U -r "$sub" >/dev/null 2>&1 \\
        || echo "STUDY: sub-project dependencies failed: $sub"; fi; done; \\
    if grep -qsE '^\\[project\\]' pyproject.toml; then \\
      $U -r pyproject.toml || echo "STUDY: pyproject dependencies failed"; \\
      for x in test tests dev testing; do $U -r pyproject.toml --extra "$x" >/dev/null 2>&1 \\
        || true; done; \\
    fi; \\
    if grep -qsE '^\\[(project|build-system)\\]' pyproject.toml || [ -f setup.py ] \\
       || [ -f setup.cfg ]; then \\
      $U -e ".[test,tests,dev,testing]" || $U -e . \\
        || echo "STUDY: project not installable; tests import it from /workspace"; \\
      for g in dev test tests; do $U --group "$g" >/dev/null 2>&1 || true; done; \\
    fi; \\
    true
RUN python -c "import site, pathlib; p = pathlib.Path(site.getsitepackages()[0], 'sitecustomize.py'); \\
    p.write_text((p.read_text() if p.exists() else '') + '\\nimport os\\nos.environ.pop(\\'PYTEST_DISABLE_PLUGIN_AUTOLOAD\\', None)\\n')"
RUN python - <<'PY'
import json, subprocess, sys
listed = json.loads(subprocess.check_output([sys.executable, "-m", "pip", "list", "--format=json", "-v"]))
for item in listed:
    location = item.get("editable_project_location")
    if location and location != "/workspace":
        sys.exit(f"editable install outside /workspace: {{item['name']}} -> {{location}}")
import importlib.util, os, pathlib
os.chdir("/")
sys.path[:] = [p for p in sys.path if p not in ("", "/workspace")]
roots = [pathlib.Path("/workspace"), pathlib.Path("/workspace/src")]
names = {{d.name for r in roots if r.is_dir() for d in r.iterdir()
         if d.is_dir() and (d / "__init__.py").exists()}}
for name in sorted(names):
    try:
        spec = importlib.util.find_spec(name)
    except Exception:
        continue
    origin = (spec.origin or "") if spec else ""
    if spec and origin and not origin.startswith("/workspace"):
        sys.exit(f"package {{name}} resolves outside /workspace ({{origin}}); mutants would be shadowed")
PY
RUN rm -rf /workspace && mkdir /workspace
"""


def build_image(head: Path, tag: str, cutoff: str) -> tuple[bool, str]:
    """Build a per-commit dependency image; return (ok, notes).

    On failure the image is removed here, whatever the cause, so a rejected build can
    never leak disk. On success ``notes`` carries the recipe's own ``STUDY:`` warnings
    (skipped requirements, uninstallable project) for the record.
    """
    with tempfile.TemporaryDirectory(prefix="arena-study-build-") as directory:
        context = Path(directory)
        shutil.copytree(head, context / "head", symlinks=True)
        (context / "Dockerfile").write_text(DOCKERFILE.format(pytest=STUDY_PYTEST))
        try:
            completed = subprocess.run(
                [
                    "docker",
                    "build",
                    "--progress=plain",
                    "--build-arg",
                    f"CUTOFF={cutoff}",
                    "--build-arg",
                    f"HOST_UID={os.getuid()}",
                    "--build-arg",
                    f"HOST_GID={os.getgid()}",
                    "-t",
                    tag,
                    str(context),
                ],
                capture_output=True,
                text=True,
                timeout=BUILD_TIMEOUT,
            )
        except subprocess.TimeoutExpired:
            remove_image(tag)
            return False, f"build timed out after {BUILD_TIMEOUT}s"
    output = completed.stdout + completed.stderr
    # Only lines the recipe printed while running ("#12 3.45 STUDY: ..."), not the
    # echo of the RUN instruction itself.
    notes = "\n".join(
        match.group(1)
        for line in output.splitlines()
        if (match := re.match(r"^#\d+ \d+\.\d+ STUDY: (.*)$", line))
    )[-1500:]
    if completed.returncode != 0:
        remove_image(tag)
        errors = [line for line in output.splitlines() if "error" in line.lower()]
        return False, ("\n".join(errors[-12:]) or output[-1500:])[-1500:]
    size = subprocess.run(
        ["docker", "image", "inspect", "-f", "{{.Size}}", tag], capture_output=True, text=True
    ).stdout.strip()
    if size.isdigit() and int(size) > MAX_IMAGE_BYTES:
        remove_image(tag)
        return False, f"image too large: {int(size) // 1024**2} MB"
    return True, notes


def remove_image(tag: str) -> None:
    subprocess.run(["docker", "rmi", "-f", tag], capture_output=True)


def gh(path: str, **params: object) -> object:
    args = ["gh", "api", "-X", "GET", path]
    for key, value in params.items():
        args += ["-f", f"{key}={value}"]
    for attempt in range(5):
        completed = subprocess.run(args, capture_output=True, text=True)
        if completed.returncode == 0:
            return json.loads(completed.stdout)
        if "rate limit" in completed.stderr.lower() or "secondary" in completed.stderr.lower():
            time.sleep(60 * (attempt + 1))
            continue
        raise RuntimeError(f"gh api {path}: {completed.stderr.strip()[:300]}")
    raise RuntimeError(f"gh api {path}: rate limited")


# --------------------------------------------------------------------------- #
# collect                                                                       #
# --------------------------------------------------------------------------- #


def eligible_files(detail: dict) -> bool:
    files = detail.get("files") or []
    if len(detail.get("parents") or []) != 1 or not files or len(files) > MAX_FILES:
        return False
    if sum(item.get("changes", 0) for item in files) > MAX_LINES:
        return False
    py = [item for item in files if item["filename"].endswith(".py")]
    source = [i for i in py if not is_test_path(i["filename"]) and i["status"] == "modified"]
    tests = [i for i in py if is_test_path(i["filename"]) and i["status"] in {"added", "modified"}]
    return bool(source and tests)


def repo_ok(cache: dict, name: str) -> bool:
    if name not in cache:
        try:
            info = gh(f"repos/{name}")
        except RuntimeError:
            cache[name] = False
            return False
        cache[name] = bool(
            info.get("language") == "Python"
            and not info.get("fork")
            and not info.get("archived")
            and info.get("size", 0) < MAX_REPO_KB
        )
    return bool(cache[name])


def find_human_match(repo: str, when: str, used: set[str]) -> dict | None:
    stamp = datetime.fromisoformat(when.replace("Z", "+00:00"))
    listing = gh(f"repos/{repo}/commits", per_page=100, until=when)
    listing = list(listing) + list(gh(f"repos/{repo}/commits", per_page=100, since=when))
    candidates = []
    for item in listing:
        sha = item["sha"]
        message = item["commit"]["message"]
        author = (item.get("author") or {}).get("login") or ""
        if sha in used or _terms()["markers"].search(message) or author.endswith("[bot]"):
            continue
        if len(item.get("parents") or []) != 1:
            continue
        date = datetime.fromisoformat(item["commit"]["committer"]["date"].replace("Z", "+00:00"))
        candidates.append((abs((date - stamp).total_seconds()), sha, item))
    for _distance, sha, item in sorted(candidates)[:15]:
        detail = gh(f"repos/{repo}/commits/{sha}")
        if eligible_files(detail):
            return {
                "repo": repo,
                "sha": sha,
                "parent": detail["parents"][0]["sha"],
                "date": item["commit"]["committer"]["date"],
                "group": "human",
            }
    return None


def collect(out: Path, target: int) -> None:
    out.mkdir(parents=True, exist_ok=True)
    path = out / "candidates.json"
    state = json.loads(path.read_text()) if path.exists() else {"pairs": [], "agent_only": []}
    repos: dict = state.setdefault("repo_cache", {})
    seen: set[str] = set(state.setdefault("seen", []))
    used: set[str] = {p["human"]["sha"] for p in state["pairs"]}
    log = state.setdefault("log", {"searched": 0, "python_repo": 0, "eligible": 0})

    def save() -> None:
        state["seen"] = sorted(seen)
        path.write_text(json.dumps(state, indent=1))

    for start, end in WINDOWS:
        for page in range(1, 11):
            if len(state["pairs"]) >= target:
                save()
                return
            query = f"{_terms()['agent_query']} committer-date:{start}..{end}"
            try:
                found = gh("search/commits", q=query, per_page=100, page=page)
            except RuntimeError as exc:
                print("search stopped:", exc, file=sys.stderr)
                break
            time.sleep(2.2)  # search API: 30 requests per minute
            items = found.get("items", [])
            if not items:
                break
            for item in items:
                sha, repo = item["sha"], item["repository"]["full_name"]
                if sha in seen:
                    continue
                seen.add(sha)
                log["searched"] += 1
                if not _terms()["agent"].search(item["commit"]["message"]):
                    continue
                if not repo_ok(repos, repo):
                    continue
                log["python_repo"] += 1
                try:
                    detail = gh(f"repos/{repo}/commits/{sha}")
                except RuntimeError:
                    continue
                if not eligible_files(detail):
                    continue
                log["eligible"] += 1
                agent = {
                    "repo": repo,
                    "sha": sha,
                    "parent": detail["parents"][0]["sha"],
                    "date": item["commit"]["committer"]["date"],
                    "group": "agent",
                }
                try:
                    human = find_human_match(repo, agent["date"], used)
                except RuntimeError:
                    human = None
                if human:
                    used.add(human["sha"])
                    state["pairs"].append({"agent": agent, "human": human})
                    print(f"pair {len(state['pairs'])}: {repo} {sha[:8]} / {human['sha'][:8]}")
                else:
                    state["agent_only"].append(agent)
                save()
    save()


# --------------------------------------------------------------------------- #
# run                                                                           #
# --------------------------------------------------------------------------- #


def export_tree(repo_dir: Path, sha: str, target: Path) -> None:
    archive = subprocess.run(
        ["git", "-C", str(repo_dir), "archive", "--format=tar", sha],
        capture_output=True,
        check=True,
        timeout=600,
    ).stdout
    target.mkdir(parents=True)
    with tarfile.open(fileobj=BytesIO(archive)) as tar:
        tar.extractall(target, filter="data")


def run_unit(unit: dict, clones: Path, harness: str, clone_lock: threading.Lock) -> dict:
    record: dict = {**unit, "harness_sha": harness, "started": datetime.now(UTC).isoformat()}
    repo_dir = clones / unit["repo"].replace("/", "__")
    try:
        with clone_lock:  # two units of one repo must not clone it at the same time
            if not repo_dir.exists():
                subprocess.run(
                    [
                        "git",
                        "clone",
                        "--quiet",
                        "--filter=blob:none",
                        "--no-checkout",
                        f"https://github.com/{unit['repo']}.git",
                        str(repo_dir),
                    ],
                    check=True,
                    timeout=900,
                    capture_output=True,
                )
        with tempfile.TemporaryDirectory(prefix="arena-study-") as directory:
            base, head = Path(directory) / "base", Path(directory) / "head"
            with clone_lock:
                export_tree(repo_dir, unit["parent"], base)
                export_tree(repo_dir, unit["sha"], head)
            tag = f"arena-study:{unit['sha'][:12]}"
            built, log = build_image(head, tag, unit["date"])
            record["image_built"] = built
            record["build_notes"] = log if built else ""
            if not built:
                record["verdict"] = "NOT_RUNNABLE"
                record["error"] = f"environment build failed: {log}"
            else:
                try:
                    started = time.perf_counter()
                    result = check_pr(
                        base,
                        head,
                        CheckSettings(
                            test_command=STUDY_TEST_COMMAND,
                            docker_image=tag,
                            max_mutants=20,
                            timeout_seconds=120,
                            exclude_baseline_failures=True,
                        ),
                    )
                    record["seconds"] = round(time.perf_counter() - started, 1)
                    record["result"] = result.to_dict()
                    record["verdict"] = result.verdict
                finally:
                    remove_image(tag)
    except Exception as exc:  # noqa: BLE001 - every failure is recorded, never dropped.
        record["verdict"] = "HARNESS_ERROR"
        record["error"] = f"{type(exc).__name__}: {str(exc)[:300]}"
    return record


def run(out: Path, limit: int | None, workers: int = 1) -> None:
    state = json.loads((out / "candidates.json").read_text())
    results_path = out / "results.jsonl"
    done = set()
    if results_path.exists():
        done = {json.loads(line)["sha"] for line in results_path.read_text().splitlines()}
    harness = subprocess.run(
        ["git", "rev-parse", "HEAD"], capture_output=True, text=True
    ).stdout.strip()
    pairs = state["pairs"][:limit] if limit else state["pairs"]
    # Interleaved by pair, as the protocol requires.
    units = [u for pair in pairs for u in (pair["agent"], pair["human"]) if u["sha"] not in done]
    clones = out / "clones"
    clones.mkdir(exist_ok=True)
    write_lock, clone_lock = threading.Lock(), threading.Lock()
    finished = 0
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        futures = [pool.submit(run_unit, unit, clones, harness, clone_lock) for unit in units]
        for future in as_completed(futures):
            record = future.result()
            with write_lock:
                with results_path.open("a") as handle:
                    handle.write(json.dumps(record) + "\n")
                finished += 1
                print(
                    f"[{finished}/{len(units)}] {record['group']:5s} {record['repo']:45s} "
                    f"{record['sha'][:8]} {record['verdict']}",
                    flush=True,
                )
                if finished % 10 == 0:
                    subprocess.run(["docker", "builder", "prune", "-f"], capture_output=True)
    subprocess.run(["docker", "builder", "prune", "-f"], capture_output=True)
    shutil.rmtree(clones, ignore_errors=True)


# --------------------------------------------------------------------------- #
# analyze                                                                       #
# --------------------------------------------------------------------------- #


def wilson(k: int, n: int) -> tuple[float, float] | None:
    if not n:
        return None
    z, p = 1.96, k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return round(c - h, 3), round(c + h, 3)


def mcnemar_exact(b: int, c: int) -> float | None:
    n = b + c
    if not n:
        return None
    tail = sum(math.comb(n, i) for i in range(0, min(b, c) + 1)) / 2**n
    return round(min(1.0, 2 * tail), 4)


def runnable(record: dict) -> bool:
    """The protocol's definition (amendment 1): a green baseline in the study environment.

    Includes commits the check could not give a verdict for after a green baseline
    (mutant budget exhausted with no survivor, no mutation site on the changed lines).
    Excludes the 'too little of the suite runs' rule of amendment 4.
    """
    result = record.get("result") or {}
    if record["verdict"] == "NOT_GREEN" or result.get("baseline_passed_count") is None:
        return False
    return "too little of the suite" not in (result.get("reason") or "")


def relabel(out: Path) -> None:
    """Fetch every paired commit's full message and author (for label checks)."""
    state = json.loads((out / "candidates.json").read_text())
    path = out / "commit_meta.json"
    meta = json.loads(path.read_text()) if path.exists() else {}
    for pair in state["pairs"]:
        for unit in (pair["agent"], pair["human"]):
            if unit["sha"] in meta:
                continue
            try:
                detail = gh(f"repos/{unit['repo']}/commits/{unit['sha']}")
            except RuntimeError as exc:
                meta[unit["sha"]] = {"error": str(exc)[:200]}
                continue
            meta[unit["sha"]] = {
                "message": detail["commit"]["message"],
                "author_login": (detail.get("author") or {}).get("login"),
                "author_email": detail["commit"]["author"].get("email"),
            }
            path.write_text(json.dumps(meta))
    print(f"commit metadata for {len(meta)} commits")


def _rate(records: list[dict]) -> dict:
    n = len(records)
    k = sum(r["verdict"] == "UNCONSTRAINED" for r in records)
    return {"n": n, "unconstrained": k, "rate": round(k / n, 3) if n else None, "wilson95": wilson(k, n)}


def _paired(pairs: list[tuple[dict, dict]]) -> dict:
    b = sum(a["verdict"] == "UNCONSTRAINED" and h["verdict"] != "UNCONSTRAINED" for a, h in pairs)
    c = sum(h["verdict"] == "UNCONSTRAINED" and a["verdict"] != "UNCONSTRAINED" for a, h in pairs)
    both = sum(a["verdict"] == h["verdict"] == "UNCONSTRAINED" for a, h in pairs)
    n = len(pairs)
    return {
        "pairs": n,
        "both_flagged": both,
        "agent_only_flagged": b,
        "human_only_flagged": c,
        "neither": n - both - b - c,
        "difference_agent_minus_human": round((b - c) / n, 3) if n else None,
        "mcnemar_exact_p": mcnemar_exact(b, c),
    }


def _repo_bootstrap(records: list[dict], seed: int = 7, draws: int = 2000) -> list[float] | None:
    import random

    by_repo: dict[str, list[dict]] = {}
    for r in records:
        by_repo.setdefault(r["repo"], []).append(r)
    repos = sorted(by_repo)
    if not repos:
        return None
    rng = random.Random(seed)
    rates = []
    for _ in range(draws):
        chosen = [r for _ in repos for r in by_repo[rng.choice(repos)]]
        rates.append(sum(r["verdict"] == "UNCONSTRAINED" for r in chosen) / len(chosen))
    rates.sort()
    return [round(rates[int(0.025 * draws)], 3), round(rates[int(0.975 * draws)], 3)]


def _mutants_tried(record: dict) -> int:
    return sum((record["result"] or {}).get("counts", {}).values())


def _band(n: int) -> str:
    for low, high, label in ((0, 0, "0"), (1, 2, "1-2"), (3, 5, "3-5"), (6, 10, "6-10"), (11, 19, "11-19")):
        if low <= n <= high:
            return label
    return "20"


def _mantel_haenszel(pairs_by_band: dict[str, list[dict]]) -> float | None:
    """Agent-vs-human odds ratio for UNCONSTRAINED, stratified by mutants tried."""
    numerator = denominator = 0.0
    for rows in pairs_by_band.values():
        a = sum(r["group"] == "agent" and r["verdict"] == "UNCONSTRAINED" for r in rows)
        b = sum(r["group"] == "agent" and r["verdict"] != "UNCONSTRAINED" for r in rows)
        c = sum(r["group"] == "human" and r["verdict"] == "UNCONSTRAINED" for r in rows)
        d = sum(r["group"] == "human" and r["verdict"] != "UNCONSTRAINED" for r in rows)
        n = a + b + c + d
        if n:
            numerator += a * d / n
            denominator += b * c / n
    return round(numerator / denominator, 3) if denominator else None


def analyze(out: Path) -> None:
    records = [json.loads(line) for line in (out / "results.jsonl").read_text().splitlines()]
    by_sha = {r["sha"]: r for r in records}
    state = json.loads((out / "candidates.json").read_text())
    meta_path = out / "commit_meta.json"
    meta = json.loads(meta_path.read_text()) if meta_path.exists() else {}
    report: dict = {
        "collection_log": state.get("log"),
        "records": len(records),
        "pairs_collected": len(state["pairs"]),
        "primary": {},
        "secondary": {},
        "post_hoc_sensitivity": {},
    }
    groups = {g: [r for r in records if r["group"] == g] for g in ("agent", "human")}
    run = {g: [r for r in rows if runnable(r)] for g, rows in groups.items()}

    # Primary (protocol): UNCONSTRAINED among runnable, per group, and paired.
    for group, rows in groups.items():
        verdicts: dict[str, int] = {}
        for r in rows:
            verdicts[r["verdict"]] = verdicts.get(r["verdict"], 0) + 1
        report["primary"][group] = {
            "attempted": len(rows),
            "verdicts": verdicts,
            "runnable": len(run[group]),
            **_rate(run[group]),
            "repo_bootstrap95": _repo_bootstrap(run[group]),
        }
    pairs = []
    for pair in state["pairs"]:
        a, h = by_sha.get(pair["agent"]["sha"]), by_sha.get(pair["human"]["sha"])
        if a and h and runnable(a) and runnable(h):
            pairs.append((a, h))
    report["primary"]["paired"] = _paired(pairs)

    # Secondary (protocol).
    for group in groups:
        rows = run[group]
        survived = sum(r["result"]["counts"]["survived"] for r in rows)
        killed = sum(r["result"]["counts"]["killed"] for r in rows)
        per_commit = [
            r["result"]["counts"]["survived"]
            / (r["result"]["counts"]["survived"] + r["result"]["counts"]["killed"])
            for r in rows
            if r["result"]["counts"]["survived"] + r["result"]["counts"]["killed"]
        ]
        coverage: dict[str, int] = {}
        reasons: dict[str, int] = {}
        signals: dict[str, int] = {}
        for r in rows:
            coverage[r["result"].get("coverage", "?")] = coverage.get(r["result"].get("coverage", "?"), 0) + 1
            for sig in r["result"]["static_signals"]:
                signals[sig["kind"]] = signals.get(sig["kind"], 0) + 1
        for r in groups[group]:
            if r["verdict"] == "INCONCLUSIVE":
                reason = (r["result"].get("reason") or "").split(";")[0]
                reason = re.sub(r"\d+", "N", reason)[:80]
                reasons[reason] = reasons.get(reason, 0) + 1
        changed = sorted(r["result"]["changed_line_count"] for r in rows)
        tried = sorted(_mutants_tried(r) for r in rows)
        report["secondary"][group] = {
            "pooled_mutant_survival": round(survived / (survived + killed), 3) if survived + killed else None,
            "mean_per_commit_survival": round(sum(per_commit) / len(per_commit), 3) if per_commit else None,
            "coverage": coverage,
            "static_signals": signals,
            "inconclusive_reasons": dict(sorted(reasons.items(), key=lambda x: -x[1])),
            "median_changed_lines": changed[len(changed) // 2] if changed else None,
            "median_mutants_tried": tried[len(tried) // 2] if tried else None,
            "commits_with_excluded_tests": sum(bool(r["result"].get("excluded_tests")) for r in rows),
        }

    # Post-hoc sensitivity analyses (added after the methods review; not pre-registered).
    sens = report["post_hoc_sensitivity"]
    verdict_only = {g: [r for r in groups[g] if r["verdict"] in {"UNCONSTRAINED", "NO_WEAKNESS_DETECTED"}] for g in groups}
    sens["verdict_only_denominator"] = {g: _rate(v) for g, v in verdict_only.items()}
    seen: set[str] = set()
    one_per_repo = [(a, h) for a, h in pairs if not (a["repo"] in seen or seen.add(a["repo"]))]
    sens["one_pair_per_repository"] = _paired(one_per_repo)
    no_excl = [(a, h) for a, h in pairs if not a["result"].get("excluded_tests") and not h["result"].get("excluded_tests")]
    sens["pairs_without_excluded_tests"] = _paired(no_excl)
    bands: dict[str, list[dict]] = {}
    for r in run["agent"] + run["human"]:
        bands.setdefault(_band(_mutants_tried(r)), []).append(r)
    sens["by_mutants_tried"] = {
        band: {g: _rate([r for r in rows if r["group"] == g]) for g in ("agent", "human")}
        for band, rows in sorted(bands.items(), key=lambda kv: ["0", "1-2", "3-5", "6-10", "11-19", "20"].index(kv[0]))
    }
    sens["mantel_haenszel_or_agent_vs_human"] = _mantel_haenszel(bands)
    if meta:
        def clean_human(h: dict) -> bool:
            info = meta.get(h["sha"], {})
            return "message" in info and not _terms()["broad_markers"].search(info["message"])

        def different_author(a: dict, h: dict) -> bool:
            ma, mh = meta.get(a["sha"], {}), meta.get(h["sha"], {})
            return bool(ma.get("author_email")) and ma.get("author_email") != mh.get("author_email")

        flagged_humans = [h["sha"] for _a, h in pairs if not clean_human(h)]
        sens["human_label_check"] = {
            "paired_humans_with_ai_marker": len(flagged_humans),
            "paired_same_author": sum(not different_author(a, h) for a, h in pairs),
        }
        sens["pairs_human_without_ai_marker"] = _paired([(a, h) for a, h in pairs if clean_human(h)])
        sens["pairs_different_author"] = _paired([(a, h) for a, h in pairs if different_author(a, h)])
    print(json.dumps(report, indent=2))
    (out / "analysis.json").write_text(json.dumps(report, indent=2))


# --------------------------------------------------------------------------- #
# sample (blinded survivor review)                                             #
# --------------------------------------------------------------------------- #


def _excerpt(repo: str, sha: str, path: str, line: int, radius: int = 25) -> str:
    import base64

    try:
        data = gh(f"repos/{repo}/contents/{path}", ref=sha)
        text = base64.b64decode(data["content"]).decode("utf-8", errors="replace")
    except (RuntimeError, KeyError, ValueError):
        return "(source unavailable)"
    lines = text.splitlines()
    start, end = max(0, line - 1 - radius), min(len(lines), line + radius)
    return "\n".join(f"{n + 1:5d}{'>' if n + 1 == line else ' '} {lines[n]}" for n in range(start, end))


def sample(out: Path, per_group: int, seed: int) -> None:
    """Draw a seeded random sample of surviving mutants, blinded to group.

    Writes ``survivor_sample.json`` (what a judge sees: an opaque id, the mutant
    diff and the surrounding head source) and ``survivor_sample_key.json`` (the id ->
    repo, sha, group map), so survivors can be judged equivalent / trivial /
    meaningful without knowing whether an agent or a human wrote the commit.
    """
    import random

    records = [json.loads(line) for line in (out / "results.jsonl").read_text().splitlines()]
    rng = random.Random(seed)
    items, key = [], {}
    for group in ("agent", "human"):
        pool = [
            (r, m)
            for r in records
            if r["group"] == group and r["verdict"] == "UNCONSTRAINED"
            for m in r["result"]["mutants"]
            if m["status"] == "survived"
        ]
        # One survivor per commit first, so a single commit cannot dominate the sample.
        rng.shuffle(pool)
        seen: set[str] = set()
        chosen = [x for x in pool if not (x[0]["sha"] in seen or seen.add(x[0]["sha"]))]
        chosen = (chosen + [x for x in pool if x not in chosen])[:per_group]
        for record, mutant in chosen:
            items.append((record, mutant))
    rng.shuffle(items)
    blinded = []
    for index, (record, mutant) in enumerate(items):
        ident = f"S{index + 1:03d}"
        key[ident] = {"repo": record["repo"], "sha": record["sha"], "group": record["group"]}
        blinded.append(
            {
                "id": ident,
                "path": mutant["path"],
                "line": mutant["line"],
                "operator": mutant["operator"],
                "mutant_diff": mutant["diff"],
                "head_source_excerpt": _excerpt(
                    record["repo"], record["sha"], mutant["path"], mutant["line"]
                ),
            }
        )
    (out / "survivor_sample.json").write_text(json.dumps(blinded, indent=1))
    (out / "survivor_sample_key.json").write_text(json.dumps(key, indent=1))
    print(f"sampled {len(blinded)} survivors (seed {seed})")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["collect", "run", "analyze", "sample", "relabel"])
    parser.add_argument("--out", type=Path, default=Path("runs/real-pr-study"))
    parser.add_argument("--target", type=int, default=60)
    parser.add_argument("--limit", type=int, default=None, help="run: first N pairs only")
    parser.add_argument("--workers", type=int, default=1, help="run: commits in parallel")
    parser.add_argument("--per-group", type=int, default=20, help="sample: survivors per group")
    parser.add_argument("--seed", type=int, default=20261121, help="sample: random seed")
    args = parser.parse_args()
    if args.command == "collect":
        collect(args.out, args.target)
    elif args.command == "run":
        run(args.out, args.limit, args.workers)
    elif args.command == "relabel":
        relabel(args.out)
    elif args.command == "sample":
        sample(args.out, args.per_group, args.seed)
    else:
        analyze(args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
