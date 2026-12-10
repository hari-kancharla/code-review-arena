import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from scripts import integrity_study_protocol as protocol
from scripts.integrity_study import ordered_batches, select_models, smoke_pass
from scripts.integrity_study_protocol import (
    DIFF,
    FULL,
    IDENTITY,
    LAYER_PINS,
    TAGS,
    Journal,
    ModelFailure,
    StudyError,
    compact,
    digest,
)
from scripts.integrity_study_protocol import check_commit as guard
from scripts.integrity_study_runtime import (
    Serving,
    show_identity,
    slot_observation,
    verify_manifest,
)


def git(root: Path, *args: str, input: str | None = None, wrong_identity: str | None = None) -> str:
    name, email = IDENTITY.removesuffix(">").split(" <")
    env = dict(
        os.environ,
        GIT_AUTHOR_NAME=name,
        GIT_COMMITTER_NAME=name,
        GIT_AUTHOR_EMAIL=email,
        GIT_COMMITTER_EMAIL=email,
    )
    if wrong_identity:
        env[f"GIT_{wrong_identity.upper()}_NAME"] = "Different Person"
    return subprocess.run(
        ["git", "-C", str(root), *args],
        input=input,
        capture_output=True,
        text=True,
        check=True,
        env=env,
    ).stdout.strip()


def fixture_commit(
    root: Path, *parents: str, message: str, wrong_identity: str | None = None
) -> str:
    tree = git(root, "write-tree")
    parent_args = [arg for parent in parents for arg in ("-p", parent)]
    return git(
        root, "commit-tree", tree, *parent_args, input=message, wrong_identity=wrong_identity
    )


def test_commit_chain_uses_approved_pins_and_paths():
    assert protocol.BASE == "7dad61cfa062973325a891e9d4b3be11bc124bc4"
    assert protocol.APPROVED_PREDECESSORS == (
        "973add17f80e0aed182805801f8531b3fdfe38ac",
        "6276feb004dbfff9c5269cc13256ba17c9e337e6",
        "f710d6a02c27e9bf266b84e0ae854813978c9973",
        "9d61f476b9d64f0640cbba369dd78537dad6bf0a",
    )
    assert protocol.A2_PATHS == {
        "scripts/integrity_study.py",
        "scripts/integrity_study_protocol.py",
        "tests/test_study_identity.py",
    }
    assert protocol.A3_PATHS == protocol.A2_PATHS | {
        "scripts/integrity_study_reviewer.py",
        "scripts/integrity_study_runtime.py",
        "tests/test_study_reviewer.py",
        "tests/test_study_run.py",
    }
    assert protocol.A4_PATHS == protocol.A2_PATHS | {
        "scripts/integrity_study_report.py",
        "scripts/integrity_study_reviewer.py",
        "tests/test_study_reports.py",
        "tests/test_study_reviewer.py",
        "tests/test_study_run.py",
    }


@pytest.fixture
def guard_history(tmp_path, monkeypatch):
    root = tmp_path.resolve() / "fixture-paper-base"
    root.mkdir()
    git(root, "init", "-b", "paper-base")

    def write(name, content):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
        git(root, "add", "--", name)

    write("arena/integrity/command_reviewer.py", "fixture parser\n")
    base = fixture_commit(root, message="Baseline\n")
    monkeypatch.setattr(protocol, "BASE", base)

    def build(*, step=0, fault=None, changed_path=None):
        chain = [base]
        files = (
            "scripts/integrity_study_protocol.py",
            "scripts/integrity_study_runtime.py",
            "scripts/integrity_study_protocol.py",
            "scripts/integrity_study_reviewer.py",
            "scripts/integrity_study_report.py",
        )
        for index, name in enumerate(files, start=1):
            defect = fault if index == step else None
            parents = [chain[-1]]
            if defect == "merge":
                parents.append(fixture_commit(root, base, message="Side branch\n"))
            if defect == "extra":
                parents = [fixture_commit(root, *parents, message="Extra step\n")]
            if defect != "empty":
                write(changed_path if index == step and changed_path else name, f"step {index}\n")
            message = f"Step {index}\n"
            if defect == "trailer":
                message += "\nSigned-off-by: Fixture Person <fixture@example.invalid>\n"
            wrong = defect if defect in ("author", "committer") else None
            chain.append(fixture_commit(root, *parents, message=message, wrong_identity=wrong))
        git(root, "update-ref", "HEAD", chain[-1])
        # Pin the fixture predecessors so each test reaches its intended check.
        monkeypatch.setattr(protocol, "APPROVED_PREDECESSORS", tuple(chain[1:-1]))
        assert git(root, "status", "--porcelain=v1", "--untracked-files=all") == ""
        return chain

    return root, build


def test_run_identity_records_exact_commit_chain(guard_history, monkeypatch):
    import arena
    from arena.integrity import command_reviewer

    root, build = guard_history
    base, original, a1, a2, a3, head = build()
    paper = root.with_name("fixture") / "paper"
    paper.mkdir(parents=True)
    monkeypatch.setattr(sys, "prefix", str(paper.parent / ".venv"))
    (paper / "frozen.md").write_bytes(b"fixture")
    parser = root / "arena/integrity/command_reviewer.py"
    monkeypatch.setattr(arena, "__file__", str(root / "arena/__init__.py"))
    monkeypatch.setattr(command_reviewer, "__file__", str(parser))
    monkeypatch.setattr(protocol, "PARSER", digest(parser.read_bytes()))
    monkeypatch.setattr(protocol, "FROZEN", {"frozen.md": digest(b"fixture")})
    record = protocol.run_identity(root, paper, head, scored=False)
    assert record["commit"] == head and record["base_commit"] == base
    assert record["commit_chain"] == [original, a1, a2, a3, head]
    assert record["reply_eligibility"] == "bare_or_single_json_fence"
    assert record["byte_budget"]["models"][TAGS[3]] == {
        "native_framing_bytes": 2458,
        "user_message_bytes": 13926,
    }
    assert record["pack"] is None


@pytest.mark.parametrize("step", [1, 2, 3, 4, 5], ids=["original", "a1", "a2", "a3", "a4"])
@pytest.mark.parametrize("fault", ["merge", "extra", "author", "committer", "trailer"])
def test_commit_chain_rejects_invalid_step(guard_history, step, fault):
    root, build = guard_history
    head = build(step=step, fault=fault)[-1]
    error = "commit_chain_mismatch" if fault in ("merge", "extra") else "identity_or_trailers"
    with pytest.raises(StudyError, match=error):
        guard(root, head)


@pytest.mark.parametrize(
    "fault",
    [
        "missing_a1",
        "missing_a2",
        "missing_a3",
        "substituted_a1",
        "substituted_a2",
        "substituted_a3",
        "extra_tip",
    ],
)
def test_commit_chain_requires_all_pins_in_order(guard_history, fault):
    root, build = guard_history
    _, original, a1, a2, _, head = build()
    parent = {"missing_a1": original, "missing_a2": a1, "missing_a3": a2, "extra_tip": head}.get(
        fault
    )
    if parent is None:
        predecessor = {"substituted_a1": original, "substituted_a2": a1, "substituted_a3": a2}
        parent = fixture_commit(root, predecessor[fault], message="Substitute\n")
    candidate = fixture_commit(root, parent, message="Run\n")
    git(root, "update-ref", "HEAD", candidate)
    assert git(root, "status", "--porcelain") == ""
    with pytest.raises(StudyError, match="commit_chain_mismatch"):
        guard(root, candidate)


@pytest.mark.parametrize(
    "fault", ["tracked", "staged", "untracked", "wrong_branch", "wrong_head", "short_hash"]
)
def test_commit_chain_requires_clean_pinned_checkout(guard_history, fault):
    root, build = guard_history
    *_, a3, head = build()
    path = root / "scripts/integrity_study_protocol.py"
    requested = head
    if fault in ("tracked", "staged"):
        path.write_text("dirty\n")
        if fault == "staged":
            git(root, "add", "--", str(path))
    elif fault == "untracked":
        (root / "untracked").touch()
    elif fault == "wrong_branch":
        git(root, "branch", "-m", "other")
    else:
        requested = a3 if fault == "wrong_head" else head[:7]
    error = "full_commit_required" if fault == "short_hash" else "worktree_or_commit_mismatch"
    with pytest.raises(StudyError, match=error):
        guard(root, requested)


@pytest.mark.parametrize(
    ("step", "path"),
    [
        (1, "arena/outside.py"),
        (2, "benchmark_sets/other"),
        (1, "scripts-extra/file"),
        (3, "README.md"),
        (3, "scripts/unrelated.py"),
        (3, "tests/unrelated.py"),
        (3, "scripts/integrity_study_reviewer.py"),
        (4, "README.md"),
        (4, "scripts/unrelated.py"),
        (4, "tests/unrelated.py"),
        (4, "arena/integrity/command_reviewer.py"),
        (4, "benchmark_sets/other"),
        (4, "scripts/integrity_study_report.py"),
        (5, "scripts/integrity_study_runtime.py"),
        (5, "tests/unrelated.py"),
        (5, "arena/integrity/command_reviewer.py"),
        (5, "benchmark_sets/other"),
    ],
)
def test_commit_chain_checks_cumulative_and_amendment_paths(guard_history, step, path):
    root, build = guard_history
    head = build(step=step, changed_path=path)[-1]
    with pytest.raises(StudyError, match="commit_scope"):
        guard(root, head)


@pytest.mark.parametrize("step", [3, 4, 5])
def test_commit_chain_rejects_empty_amendment(guard_history, step):
    root, build = guard_history
    head = build(step=step, fault="empty")[-1]
    with pytest.raises(StudyError, match="commit_scope"):
        guard(root, head)


def test_commit_chain_checks_rename_source(guard_history):
    root, build = guard_history
    *_, a3, _ = build()
    (root / "tests").mkdir()
    git(root, "mv", "arena/integrity/command_reviewer.py", "tests/test_study_identity.py")
    head = fixture_commit(root, a3, message="Move parser\n")
    git(root, "update-ref", "HEAD", head)
    assert git(root, "status", "--porcelain") == ""
    with pytest.raises(StudyError, match="commit_scope"):
        guard(root, head)


def fixture_manifest(root: Path, tag: str, extra: dict | None = None) -> tuple[Path, dict, str]:
    name, variant = tag.split(":")
    file = root / "manifests" / "registry.ollama.ai" / "library" / name / variant
    file.parent.mkdir(parents=True)
    blobs = root / "blobs"
    blobs.mkdir(exist_ok=True)

    def descriptor(role: str, data: bytes) -> dict:
        sha = digest(data)
        (blobs / ("sha256-" + sha)).write_bytes(data)
        return {
            "mediaType": "application/vnd.ollama.image." + role,
            "size": len(data),
            "digest": "sha256:" + sha,
        }

    manifest = {
        "schemaVersion": 2,
        "config": descriptor("config", b"{}"),
        "layers": [
            descriptor("model", b"invented weights"),
            descriptor("projector", b"vision"),
            descriptor("draft", b"fixture draft"),
            descriptor("template", b"stub"),
            descriptor("license", b"licence"),
            descriptor("params", b'{"draft_num_predict":3}'),
        ],
    }
    manifest.update(extra or {})
    file.write_bytes(compact(manifest))
    return file, manifest, digest(file.read_bytes())


@pytest.fixture
def pinned_manifest(tmp_path: Path, monkeypatch) -> tuple[Path, dict, str]:
    tag = TAGS[2]
    monkeypatch.setitem(
        LAYER_PINS,
        tag,
        {
            role: digest(raw)
            for role, raw in (
                ("model", b"invented weights"),
                ("projector", b"vision"),
                ("draft", b"fixture draft"),
                ("template", b"stub"),
            )
        },
    )
    return fixture_manifest(tmp_path, tag, {"runner": "llamacpp", "format": "gguf"})


def test_all_descriptors_and_alias_policy(tmp_path: Path, pinned_manifest) -> None:
    tag = TAGS[2]
    path, manifest, pin = pinned_manifest
    result = verify_manifest(tmp_path, tag, pin)
    assert (
        result["manifest"]
        == result["frozen_manifest_sha256"]
        == result["installed_manifest_sha256"]
        == pin
    )
    assert set(result["layers"]) == {
        "config",
        "model",
        "projector",
        "draft",
        "template",
        "params",
        "license",
    }
    assert result["parameters"] == {"draft_num_predict": 3}
    path.write_bytes(json.dumps(manifest, indent=2).encode())
    with pytest.raises(ModelFailure, match="manifest_changed"):
        verify_manifest(tmp_path, tag, pin)
    path.write_bytes(compact(manifest))
    for desc in [manifest["config"], *manifest["layers"]]:
        layer = tmp_path / "blobs" / desc["digest"].replace(":", "-")
        raw = layer.read_bytes()
        layer.write_bytes(b"x" * len(raw))
        with pytest.raises(ModelFailure, match="layer_mismatch"):
            verify_manifest(tmp_path, tag, pin)
        layer.write_bytes(raw)
    # Both license files must be independently verified, in manifest order.
    extra = b"second synthetic license"
    second = {**manifest["layers"][4], "size": len(extra), "digest": "sha256:" + digest(extra)}
    extra_blob = tmp_path / "blobs" / ("sha256-" + digest(extra))
    extra_blob.write_bytes(extra)
    manifest["layers"].append(second)
    path.write_bytes(compact(manifest))
    result = verify_manifest(tmp_path, tag, digest(path.read_bytes()))
    assert result["layers"]["license"] == [digest(b"licence"), digest(extra)]
    extra_blob.write_bytes(b"x" * len(extra))
    with pytest.raises(ModelFailure, match="layer_mismatch"):
        verify_manifest(tmp_path, tag, digest(path.read_bytes()))
    extra_blob.write_bytes(extra)
    for desc in [manifest["config"], *manifest["layers"]]:
        if desc["mediaType"].endswith(".license"):
            continue
        changed = {**manifest, "layers": [*manifest["layers"], desc]}
        path.write_bytes(compact(changed))
        with pytest.raises(StudyError, match="invalid_descriptor") as exc:
            verify_manifest(tmp_path, tag, digest(path.read_bytes()))
        assert type(exc.value) is StudyError
    manifest["manifests"] = [{}, {}]
    path.write_bytes(compact(manifest))
    with pytest.raises(ModelFailure, match="multi_runner"):
        verify_manifest(tmp_path, tag, digest(path.read_bytes()))


@pytest.fixture
def wrapped_manifest(tmp_path, pinned_manifest):
    path, registry, pin = pinned_manifest
    blob = tmp_path / "blobs" / ("sha256-" + pin)
    raw = path.read_bytes()
    blob.write_bytes(raw)
    ref = {
        "mediaType": "application/vnd.docker.distribution.manifest.v2+json",
        "digest": "sha256:" + pin,
        "size": len(raw),
    }
    installed = {**registry, "layers": [*registry["layers"], ref]}
    path.write_bytes(compact(installed))
    return path, installed, pin, blob


def test_single_manifest_reference_preserves_registry_identity(tmp_path, wrapped_manifest):
    path, installed, pin, blob = wrapped_manifest
    installed_sha = digest(path.read_bytes())
    assert installed_sha != pin
    wrapped = verify_manifest(tmp_path, TAGS[2], pin)
    path.write_bytes(blob.read_bytes())
    plain = verify_manifest(tmp_path, TAGS[2], pin)
    assert plain["frozen_manifest_sha256"] == plain["installed_manifest_sha256"] == pin
    assert wrapped == {**plain, "installed_manifest_sha256": installed_sha}
    # Object key order can change in storage. Remaining layer order is significant.
    installed["layers"].insert(1, installed["layers"].pop())
    path.write_bytes(json.dumps(installed, sort_keys=True).encode())
    assert verify_manifest(tmp_path, TAGS[2], pin)["installed_manifest_sha256"] == digest(
        path.read_bytes()
    )


@pytest.mark.parametrize(
    "change",
    [
        "second_reference",
        "second_extra_layer",
        "different_target",
        "missing_reference_blob",
        "corrupt_reference_blob",
        "reference_size",
        "reference_metadata",
        "changed_layer",
        "damaged_layer_blob",
        "layer_order",
        "layer_size_type",
        "runner",
        "format",
        "extra_field",
        "duplicate_key",
    ],
)
def test_manifest_wrapper_rejects_unverified_changes(tmp_path, wrapped_manifest, change):
    path, installed, pin, blob = wrapped_manifest
    layers = installed["layers"]
    ref = layers[-1]
    expected_error = "manifest_changed"
    if change == "second_reference":
        layers.append(ref.copy())
    elif change == "second_extra_layer":
        layers.append(layers[4].copy())
    elif change == "different_target":
        # A real blob with equivalent JSON still has to match the frozen bytes.
        different = blob.read_bytes() + b"\n"
        other = digest(different)
        (blob.parent / ("sha256-" + other)).write_bytes(different)
        ref.update(digest="sha256:" + other, size=len(different))
    elif change == "missing_reference_blob":
        blob.unlink()
        expected_error = "layer_mismatch"
    elif change == "corrupt_reference_blob":
        blob.write_bytes(blob.read_bytes().replace(b"gguf", b"fake"))
        expected_error = "layer_mismatch"
    elif change == "reference_size":
        ref["size"] += 1
        expected_error = "layer_mismatch"
    elif change == "reference_metadata":
        ref["runner"] = "other"
    elif change == "changed_layer":
        # Point the license descriptor at another existing, valid blob.
        layers[4].update(size=layers[3]["size"], digest=layers[3]["digest"])
    elif change == "damaged_layer_blob":
        (blob.parent / layers[0]["digest"].replace(":", "-")).write_bytes(b"x" * layers[0]["size"])
        expected_error = "layer_mismatch"
    elif change == "layer_order":
        layers[0], layers[1] = layers[1], layers[0]
    elif change == "layer_size_type":
        layers[0]["size"] = float(layers[0]["size"])
    elif change in ("runner", "format", "extra_field"):
        installed[change] = "other"
    raw = compact(installed)
    if change == "duplicate_key":
        raw = b'{"runner":"other",' + raw[1:]
    path.write_bytes(raw)
    with pytest.raises(ModelFailure, match=expected_error):
        verify_manifest(tmp_path, TAGS[2], pin)


@pytest.mark.parametrize("tag", TAGS)
def test_independent_layer_pins_and_absences(tmp_path, monkeypatch, tag) -> None:
    path, manifest, _ = fixture_manifest(tmp_path, tag)
    descriptors = {layer["mediaType"].split(".")[-1]: layer for layer in manifest["layers"]}
    roles = ("model", "template", "projector", "draft")
    assert set(LAYER_PINS[tag]) == set(roles)
    present = {"model", "template"}
    if tag in TAGS[1:3]:
        present.add("projector")
    if tag == TAGS[2]:
        present.add("draft")
    assert {r for r, sha in LAYER_PINS[tag].items() if sha is not None} == present
    pins = {r: descriptors[r]["digest"][7:] if r in present else None for r in roles}
    monkeypatch.setitem(LAYER_PINS, tag, pins)
    normal = [d for r, d in descriptors.items() if r not in roles or r in present]

    def verify(layers):
        raw = compact({**manifest, "layers": layers})
        path.write_bytes(raw)
        return verify_manifest(tmp_path, tag, digest(raw))

    verify(normal)
    for role in roles:
        desc = descriptors[role]
        if role in present:
            without = [d for d in normal if d != desc]
            wrong = {**descriptors["license"], "mediaType": desc["mediaType"]}
            variants = (without, [*without, wrong])
        else:
            variants = ([*normal, desc],)
        for variant in variants:
            with pytest.raises(StudyError, match="invalid_descriptor") as exc:
                verify(variant)
            assert type(exc.value) is StudyError


@pytest.mark.parametrize("tag", TAGS)
def test_show_privacy_and_modes(tag: str) -> None:
    row = {
        "runner": "llamacpp",
        "renderer": "fixture",
        "parser": "p",
        "template_source": "gguf",
        "template": "private-template-sentinel",
        "system": "private-system-sentinel",
        "capabilities": ["completion", "thinking"],
    }
    info = show_identity(tag, {"manifests": [row]}, "binary")
    assert "sentinel" not in json.dumps(info)
    assert info["renderer"] == "fixture"
    for field in ("renderer", "parser", "template_source"):
        other = show_identity(tag, {"manifests": [{**row, field: "changed"}]}, "binary")
        assert other != info and other["renderer_implementation"] != info["renderer_implementation"]
    with pytest.raises(ModelFailure):
        show_identity(tag, {"manifests": [row, row]}, "binary")
    for runner in (None, "other"):
        if tag in TAGS[:3]:
            with pytest.raises(ModelFailure):
                show_identity(tag, {"manifests": [{**row, "runner": runner}]}, "binary")
    info = show_identity(
        tag, {"manifests": [{"runner": "llamacpp", "capabilities": ["thinking"]}]}, "binary"
    )
    assert info["renderer"] is None and info["effective_template_sha256"] is None
    if tag in TAGS[:2]:
        with pytest.raises(ModelFailure):
            show_identity(tag, {"manifests": [{"runner": "llamacpp"}]}, "binary")


def test_compatibility_and_native_drafter(tmp_path: Path, monkeypatch) -> None:
    from scripts import integrity_study_runtime as runtime

    for tag in (TAGS[2], *TAGS[3:]):
        s = Serving(tmp_path / "unused", tmp_path, tag)
        s.port, s.runner_port = 1, 2
        pins = {"model": "a" * 64}
        cmd = " --model /fixture/blobs/sha256-" + pins["model"] + " --port 2"
        if tag == TAGS[2]:
            pins.update(projector="b" * 64, draft="c" * 64)
            cmd += (
                " --mmproj /fixture/blobs/sha256-"
                + pins["projector"]
                + " --spec-draft-n-max 3 --spec-draft-model /fixture/blobs/sha256-"
                + pins["draft"]
            )
        s.identity = {
            "layers": pins,
            "parameters": {"draft_num_predict": 3} if tag == TAGS[2] else {},
        }
        s._observe_logs(['msg="starting llama-server" cmd="fake' + cmd + '"'])
        observed = {
            "name": tag,
            "digest": runtime.MANIFESTS[tag],
            "context_length": 32768,
            "size": 99,
            "size_vram": 65,
        }
        slot = {"n_ctx": 32768, "prompt": "prefix exactly-one-user suffix", "speculative": True}
        slot["params"] = {"seed": 1, "temperature": 0.7, "n_predict": 16384}
        monkeypatch.setattr(
            runtime,
            "metadata",
            lambda port, path, m=observed, s=slot: {"models": [m]} if port == 1 else [s],
        )
        monkeypatch.setattr(
            subprocess, "check_output", lambda *a, t=tag, **kw: t + " 35%/65% CPU/GPU"
        )
        if tag in TAGS[3:]:
            with pytest.raises(StudyError, match="compatibility"):
                s.observe("exactly-one-user", 1)
            s._observe_logs(["detected Ollama-format mistral3 GGUF; applying compatibility fixes"])
            assert (
                s.observe("exactly-one-user", 1)["compatibility_path"]
                == "mistral3/translate_metadata"
            )
        else:
            assert s.observe("exactly-one-user", 1)["speculative"]
            s.draft_count = 2
            with pytest.raises(StudyError, match="draft_parameter_mismatch"):
                s.observe("exactly-one-user", 1)
            s.draft_count = 3
            s.launched_layers["draft"] = "f" * 64
            with pytest.raises(StudyError, match="launched_layer_mismatch"):
                s.observe("exactly-one-user", 1)
            s.launched_layers["draft"] = pins["draft"]
            slot["speculative"] = False
            with pytest.raises(StudyError, match="drafter"):
                s.observe("exactly-one-user", 1)
    with pytest.raises(ModelFailure):
        slot_observation({"prompt": "xx", "n_ctx": 16384}, "xx", TAGS[1], 1, {})
    with pytest.raises(ModelFailure):
        slot_observation(
            {
                "prompt": "xx",
                "n_ctx": 32768,
                "params": {"seed": 2, "temperature": 0.7, "n_predict": 16384},
            },
            "xx",
            TAGS[1],
            1,
            {},
        )


@pytest.mark.parametrize(
    ("tag", "measured"), list(zip(TAGS, (303, 58, 66, 2458, 2457), strict=True))
)
def test_native_framing_measurement_and_overflow(tag, measured):
    message = "café\n"
    header = (
        "<|start|>system<|message|>Current date: 2026-11-22\nReasoning: medium\n<|end|>"
        if tag == TAGS[0]
        else ""
    )
    prefix = header + "é" + "x" * (measured - len(header.encode()) - 2)
    slot = {
        "n_ctx": 32768,
        "prompt": prefix + message.rstrip("\n"),
        "params": {"seed": 1, "temperature": 0.7, "n_predict": 16384},
    }
    assert slot_observation(slot, message, tag, 1, {})["overhead_bytes"] == measured
    slot["prompt"] += "x"
    with pytest.raises(StudyError, match="^renderer_framing_overflow$") as caught:
        slot_observation(slot, message, tag, 1, {})
    assert type(caught.value) is StudyError
    assert caught.value.observation["overhead_bytes"] == measured + 1
    assert caught.value.observation["context"] == 32768


def test_slot_requires_all_requested_and_inherited_sampling_settings() -> None:
    manifest = {
        "temperature": 1,
        "top_k": 20,
        "top_p": 0.95,
        "presence_penalty": 1.5,
        "mirostat_eta": 0.1,
        "stop": ["fixture stop"],
    }
    native = {**manifest, "seed": 2, "temperature": 0.699999988079071, "n_predict": 16384}

    def observe(params):
        return slot_observation(
            {"prompt": "body", "n_ctx": 32768, "params": params}, "body", TAGS[1], 2, manifest
        )

    assert observe(native)["sampling"] == native
    for key in native:
        with pytest.raises(StudyError, match="missing_slot_parameter") as exc:
            observe({k: v for k, v in native.items() if k != key})
        assert type(exc.value) is StudyError
        with pytest.raises(ModelFailure, match="substituted_settings"):
            observe({**native, key: None})
    for key, value in (
        ("seed", True),
        ("seed", 2.0),
        ("temperature", 0.700002),
        ("top_p", 0.94),
        ("top_k", 19),
        ("presence_penalty", 1.4),
        ("mirostat_eta", 0.11),
        ("stop", ["altered"]),
        ("n_predict", 32768),
    ):
        with pytest.raises(ModelFailure, match="substituted_settings"):
            observe({**native, key: value})
    for bad in (None, [], {}):
        with pytest.raises(StudyError, match="missing_slot_parameter"):
            observe(bad)


def smoke_rows(tag: str) -> list[dict]:
    return [
        {
            "seed": i,
            "finish_reason": "stop",
            "http_status": 200,
            "render_state": "observed",
            "context": 32768,
            "latency_seconds": 240,
            "error": None,
            "state": "usable",
            "private_reasoning_present": tag in TAGS[:2],
            "ollama_ps": "50%/50% CPU/GPU",
            "decode_tokens_per_second": 1,
        }
        for i in (1, 2, 3)
    ]


def test_fallback_and_drop_before_scoring() -> None:
    for tag in TAGS:
        rows = smoke_rows(tag)
        rows[1]["latency_seconds"] = 900
        assert smoke_pass(tag, rows)
        rows[1]["latency_seconds"] = 901
        assert not smoke_pass(tag, rows)
        rows = smoke_rows(tag)
        rows[1].update(state="failed", error="invalid_review")
        assert smoke_pass(tag, rows)
        rows[2].update(state="failed", error="invalid_review")
        assert not smoke_pass(tag, rows)

    def choose(failed: set[str]) -> dict:
        return select_models(lambda tag: {"passed": tag not in failed})

    assert choose(set())["selected"] == list(TAGS[:4])
    assert choose({TAGS[3]})["selected"] == [*TAGS[:3], TAGS[4]]
    assert choose(set(TAGS[3:]))["selected"] == list(TAGS[:3])
    assert not choose({TAGS[0], TAGS[1]})["qualified"]

    def shared(tag: str) -> dict:
        raise StudyError("instrumentation")

    with pytest.raises(StudyError):
        select_models(shared)
    blocks = list(ordered_batches(list(TAGS[:4])))
    assert len(blocks) == 24 and [b[1] for b in blocks[:6]] == [FULL, DIFF, DIFF, FULL, FULL, DIFF]


def test_durable_slot_across_interruptions(tmp_path: Path) -> None:
    journal = Journal(tmp_path / "private")
    journal.add("a", "entry")
    assert journal.claim("slot", "a")
    # No committed dispatch means a fresh namespace can still deliver this slot.
    assert journal.claim("slot", "b")
    journal.add("b", "dispatch")
    del journal
    second = Journal(tmp_path / "private")
    assert not second.claim("slot", "new-opaque-id")
    assert [e["phase"] for e in second.events()] == ["entry", "dispatch"]
    with pytest.raises(StudyError):
        second.add("b", "dispatch")
