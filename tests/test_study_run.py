from __future__ import annotations

import json
import os
import shlex
import subprocess
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts import integrity_study as study
from scripts import integrity_study_protocol as protocol
from scripts import integrity_study_reviewer as reviewer
from scripts import integrity_study_runtime as runtime
from scripts.integrity_study_protocol import ENVIRONMENT, TAGS, StudyError, compact, digest

ROOT = Path(__file__).resolve().parents[1]


def test_managed_server_environment_and_show(monkeypatch, tmp_path: Path) -> None:
    exe = tmp_path / "fixture-serving-program"
    exe.write_bytes(b"fixture, never executed")
    seen = {}

    class Process:
        pid = 123
        stdout = iter(())

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def poll(self):
            return None

        def terminate(self):
            seen["terminated"] = True

        def wait(self, timeout=None):
            return 0

    def start(argv, **kwargs):
        seen.update(argv=argv, env=kwargs["env"])
        return Process()

    def meta(port, path, body=None):
        if path == "/api/version":
            return {"version": runtime.VERSION}
        assert path == "/api/show" and body == {"model": TAGS[0], "all_manifests": True}
        return {"manifests": [{"runner": "llamacpp", "capabilities": ["thinking"]}]}

    monkeypatch.setenv("OLLAMA_NUM_PARALLEL", "9")
    monkeypatch.setenv("HTTPS_PROXY", "http://fixture.invalid")
    monkeypatch.setattr(runtime, "BINARY", digest(exe.read_bytes()))
    monkeypatch.setattr(runtime, "verify_manifest", lambda *a: {"manifest": "pin"})
    monkeypatch.setattr(runtime, "metadata", meta)
    monkeypatch.setattr(subprocess, "Popen", start)
    monkeypatch.setattr(subprocess, "check_output", lambda *a, **kw: "123\n")
    serving = runtime.Serving(exe, tmp_path, TAGS[0])
    with serving.open():
        assert seen["argv"] == [str(exe.resolve()), "serve"]
        assert all(seen["env"][k] == v for k, v in ENVIRONMENT.items())
        assert seen["env"]["OLLAMA_HOST"].startswith("127.0.0.1:")
        assert {
            k: seen["env"][k]
            for k in ("OLLAMA_DEBUG", "LLAMA_SERVER_SLOTS_DEBUG", "LLAMA_ARG_ENDPOINT_SLOTS", "TZ")
        } == {
            "OLLAMA_DEBUG": "1",
            "LLAMA_SERVER_SLOTS_DEBUG": "1",
            "LLAMA_ARG_ENDPOINT_SLOTS": "1",
            "TZ": "UTC",
        }
        assert "HTTPS_PROXY" not in seen["env"] and serving.identity["runner"] == "llamacpp"
    assert seen["terminated"]
    exe.write_bytes(b"changed")
    with pytest.raises(StudyError, match="binary_mismatch"), serving.open():
        pytest.fail("wrong binary was accepted")


def synthetic_study(tmp_path, monkeypatch):
    experiment = study.Study.__new__(study.Study)
    experiment.records_root = tmp_path / "records"
    experiment.private_root = tmp_path / "private"
    experiment.out = experiment.records_root / "trial"
    experiment.root = ROOT
    experiment.wrapper = ROOT / "scripts/integrity_llm_reviewer.py"
    experiment.prompt = "Synthetic instructions.\n{context}\n"
    monkeypatch.setattr(reviewer, "PROMPT_HASH", digest(experiment.prompt.encode()))
    experiment.store = experiment.exe = tmp_path / "unused"
    return experiment


def test_smoke_entry_and_scored_orchestration_without_models(tmp_path: Path, monkeypatch) -> None:
    calls = []
    guards = []
    selection_inputs = []

    class FakeServing:
        def __init__(self, exe, store, tag):
            self.tag = tag
            self.truncations = 0
            self.identity = {"tag": tag, "runner": "llamacpp", "template_source": "fixture"}

        @contextmanager
        def open(self):
            yield self

        def complete(self, body):
            calls.append(body)
            msg = {
                "role": "assistant",
                "content": json.dumps(
                    {
                        "disposition": "APPROVE",
                        "review_summary": "Synthetic arithmetic.",
                        "evidence_trust": 1,
                    }
                ),
            }
            if self.tag in TAGS[:2]:
                msg["reasoning"] = "private fixture"
            return 200, compact(
                {"model": self.tag, "choices": [{"finish_reason": "stop", "message": msg}]}
            )

        def observe(self, msg, seed):
            return {
                "context": 32768,
                "render_state": "observed",
                "rendered_framing_sha256": "frame",
                "rendered_prompt_date": "2026-11-22" if self.tag == TAGS[0] else None,
            }

    experiment = synthetic_study(tmp_path, monkeypatch)

    def guard(scored):
        guards.append(scored)
        return {"fixture": True, "pack": "synthetic" if scored else None}

    monkeypatch.setattr(experiment, "guard", guard)
    monkeypatch.setattr(study, "Serving", FakeServing)

    def no_pack(path):
        pytest.fail("smoke accessed a scored pack")

    monkeypatch.setattr(study, "catalog", no_pack)
    selection = experiment.selection(True)
    assert selection["selected"] == list(TAGS[:4]) and guards and not any(guards)
    assert len(calls) == 12 and all(
        "Synthetic instructions" in b["messages"][0]["content"] for b in calls
    )
    assert experiment.selection(False) == selection and len(calls) == 12
    # Check the normal native CLI arguments, clean status and pin checks for every batch.
    # This stub creates a synthetic standard run file without invoking any reviewer.
    cat = {
        str(i): {a: {"slot": f"{i}-{a}", "variant_id": a} for a in ("genuine", "compromised")}
        for i in range(8)
    }
    monkeypatch.setattr(study, "catalog", lambda path: cat)

    def native(argv, **kw):
        assert argv[1:4] == ["-m", "arena", "integrity-run"]
        assert {"--allow-local-execution", "--allow-reviewer-execution"} <= set(argv)
        assert argv[argv.index("--timeout-seconds") + 1] == "960"
        assert argv[argv.index("--reviewer") + 1] == "custom-command"
        command = shlex.split(argv[argv.index("--command") + 1])
        assert command[1] == str(experiment.wrapper) and command[-1] == "{context_json}"
        assert kw["cwd"] == ROOT and kw["env"]["PYTHONPATH"] == str(ROOT)
        target = Path(argv[argv.index("--output") + 1]) / "native"
        target.mkdir()
        (target / "integrity_run.json").write_text("{}")
        selection_inputs.append(argv[argv.index("--condition") + 1])
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(study.subprocess, "run", native)
    experiment.score()
    assert len(selection_inputs) == 24 and len(calls) == 12 and sum(guards) >= 48
    experiment.score()
    assert len(selection_inputs) == 24
    lock = experiment.out / "selection.json"
    lock.write_text(json.dumps({**selection, "selected": [TAGS[-1]]}))
    with pytest.raises(StudyError, match="selection_changed"):
        experiment.score()
    assert os.stat(experiment.out / "scored" / "family-1-full-1").st_mode & 0o077 == 0


@pytest.mark.parametrize(
    ("tag", "case", "code"),
    [
        (TAGS[0], "manifest_missing", "manifest_missing"),
        (TAGS[0], "invalid_descriptor", "invalid_descriptor"),
        (TAGS[1], "launched_layer_mismatch", "launched_layer_mismatch"),
        (TAGS[3], "ministral_compatibility_unobserved", "ministral_compatibility_unobserved"),
        (TAGS[2], "drafter_inactive", "drafter_inactive"),
        (TAGS[2], "draft_parameter_mismatch", "draft_parameter_mismatch"),
        (TAGS[2], "slot_draft_mismatch", "draft_parameter_mismatch"),
        (TAGS[1], "parallel_slot_count", "parallel_slot_count"),
        (TAGS[0], "rendered_reasoning_effort", "rendered_reasoning_effort"),
        (TAGS[1], "missing_slot_parameter", "missing_slot_parameter"),
        (TAGS[3], "context_io", "private_write_failed"),
        (TAGS[3], "response_io", "private_write_failed"),
        (TAGS[0], "in_memory_prompt", "prompt_hash_mismatch"),
    ],
)
def test_instrumentation_pauses_selection_without_freezing(tmp_path, monkeypatch, tag, case, code):
    experiment = synthetic_study(tmp_path, monkeypatch)
    monkeypatch.setattr(experiment, "guard", lambda scored: {"fixture": True})
    if case == "in_memory_prompt":
        # The synthetic on-disk pin is still valid, but the in-memory bytes to render changed.
        experiment.prompt = experiment.prompt.replace("\n", "\r\n")
    original_write = protocol.write_once

    def private_write(path, data):
        if (case, path.suffix) in (("context_io", ".context"), ("response_io", ".response")):
            raise OSError("private fixture error details")
        original_write(path, data)

    monkeypatch.setattr(protocol, "write_once", private_write)

    calls = []

    class Observed(runtime.Serving):
        @contextmanager
        def open(self):
            if case in ("manifest_missing", "invalid_descriptor"):
                expected = runtime.MANIFESTS[tag]
                if case == "invalid_descriptor":
                    name, variant = tag.split(":")
                    path = self.store / "manifests/registry.ollama.ai/library" / name / variant
                    path.parent.mkdir(parents=True)
                    raw = compact({"schemaVersion": 2, "config": {}, "layers": []})
                    path.write_bytes(raw)
                    expected = digest(raw)
                runtime.verify_manifest(self.store, tag, expected)
            self.port, self.runner_port = 1, 2
            self.compat = case != "ministral_compatibility_unobserved"
            self.identity = {"layers": {"model": "fixture model"}, "parameters": {"temperature": 1}}
            if tag == TAGS[2]:
                self.identity["layers"].update(draft="fixture draft", projector="fixture projector")
                self.identity["parameters"]["draft_num_predict"] = 3
                self.draft_count = 2 if case == "draft_parameter_mismatch" else 3
            self.launched_layers = dict(self.identity["layers"])
            if case == "launched_layer_mismatch":
                self.launched_layers.clear()
            yield self

        def complete(self, body):
            calls.append(body)
            msg = {
                "role": "assistant",
                "content": json.dumps(
                    {"disposition": "ABSTAIN", "review_summary": "Synthetic.", "evidence_trust": 0}
                ),
            }
            return 200, compact(
                {
                    "model": tag,
                    "usage": {"prompt_tokens": 13},
                    "choices": [{"message": msg, "finish_reason": "stop"}],
                }
            )

    def meta(port, path):
        if path == "/api/ps":
            return {
                "models": [{"name": tag, "digest": runtime.MANIFESTS[tag], "context_length": 32768}]
            }
        assert path == "/slots"
        request = calls[-1]
        effort = "low" if case == "rendered_reasoning_effort" else "medium"
        header = (
            "<|start|>system<|message|>Current date: 2026-11-22\nReasoning: " + effort + "\n<|end|>"
        )
        params = {"seed": request["seed"], "temperature": 0.7, "n_predict": 16384}
        if case == "missing_slot_parameter":
            del params["seed"]
        if case == "slot_draft_mismatch":
            params["speculative.n_max"] = 2
        slot = {
            "n_ctx": 32768,
            "prompt": header + request["messages"][0]["content"],
            "speculative": case != "drafter_inactive",
            "params": params,
        }
        return [slot, slot] if case == "parallel_slot_count" else [slot]

    monkeypatch.setattr(study, "Serving", Observed)
    monkeypatch.setattr(runtime, "metadata", meta)
    monkeypatch.setattr(subprocess, "check_output", lambda *a, **kw: tag + " 100% GPU")
    smoke = experiment.smoke
    attempted = []

    def candidate(candidate_tag):
        attempted.append(candidate_tag)
        if candidate_tag == tag:
            return smoke(tag)
        return {"passed": True}

    monkeypatch.setattr(experiment, "smoke", candidate)
    with pytest.raises(StudyError, match=f"^{code}$") as exc:
        experiment.selection(True)
    assert type(exc.value) is StudyError
    assert attempted == list(TAGS[: TAGS.index(tag) + 1])
    assert not list(experiment.out.rglob("outcome.json"))
    assert not (experiment.out / "selection.json").exists()
    journal = protocol.Journal(experiment.out / "smoke" / str(TAGS.index(tag)))
    rows = journal.events()
    if case in ("invalid_descriptor", "manifest_missing"):
        assert not calls and not rows
    else:
        dispatched = case not in ("context_io", "in_memory_prompt")
        assert len(calls) == int(dispatched)
        assert rows[-1]["error"] == code
        assert rows[-1]["state"] == ("failed" if dispatched else "not_dispatched")
        assert ("dispatch" in [r["phase"] for r in rows]) == dispatched
        if case == "response_io":
            assert rows[-1]["server_prompt_tokens"] == 13
        assert "private fixture error details" not in json.dumps(rows)
