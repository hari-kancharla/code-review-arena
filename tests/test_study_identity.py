import json
import os
import subprocess
from pathlib import Path

import pytest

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


def git(root: Path, *args: str, input: str | None = None, other: bool = False) -> str:
    env = dict(
        os.environ,
        GIT_AUTHOR_NAME="Other" if other else IDENTITY.split(" <")[0],
        GIT_COMMITTER_NAME=IDENTITY.split(" <")[0],
        GIT_AUTHOR_EMAIL=IDENTITY.split("<")[1][:-1],
        GIT_COMMITTER_EMAIL=IDENTITY.split("<")[1][:-1],
    )
    return subprocess.run(
        ["git", "-C", str(root), *args],
        input=input,
        capture_output=True,
        text=True,
        check=True,
        env=env,
    ).stdout.strip()


def test_disposable_git_guard(tmp_path: Path) -> None:
    root = tmp_path.resolve()
    git(root, "init", "-b", "paper-base")
    (root / "scripts").mkdir()
    (root / "scripts/base").write_text("baseline")
    git(root, "add", "scripts/base")
    base = git(root, "commit-tree", git(root, "write-tree"), input="Baseline\n")
    git(root, "update-ref", "HEAD", base)
    (root / "scripts/new").write_text("study")
    git(root, "add", "scripts/new")
    tree = git(root, "write-tree")

    def child(parent: str = base, msg: str = "Study\n", other: bool = False) -> str:
        sha = git(root, "commit-tree", tree, "-p", parent, input=msg, other=other)
        git(root, "update-ref", "HEAD", sha)
        return sha

    new = child()
    guard(root, new, base=base)
    for file in ("scripts/new", "untracked"):
        path = root / file
        path.write_text("dirty")
        with pytest.raises(StudyError):
            guard(root, new, base=base)
        if file == "untracked":
            path.unlink()
        else:
            path.write_text("study")
    with pytest.raises(StudyError):
        guard(root, base, base=base)
    with pytest.raises(StudyError):
        guard(root, child(parent=new), base=base)
    with pytest.raises(StudyError):
        guard(root, child(other=True), base=base)
    with pytest.raises(StudyError):
        guard(root, child(msg="Study\n\nSigned-off-by: Some Author\n"), base=base)
    for path in ("arena/integrity/z", "benchmark_sets/p/z"):
        git(root, "update-ref", "HEAD", base)
        git(root, "read-tree", base)
        p = root / path
        p.parent.mkdir(parents=True, exist_ok=True)
        (root / "scripts/base").rename(p)
        git(root, "add", "scripts/base", path)
        tree = git(root, "write-tree")
        bad = child()
        # The extraneous synthetic file must not be the reason for rejection.
        (root / "scripts/new").unlink(missing_ok=True)
        assert git(root, "status", "--porcelain") == ""
        with pytest.raises(StudyError, match="commit_scope"):
            guard(root, bad, base=base)
        p.rename(root / "scripts/base")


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
