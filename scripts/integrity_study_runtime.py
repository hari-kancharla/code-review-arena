"""A privately owned loopback server and observations from its single native slot."""

from __future__ import annotations

import http.client
import json
import os
import re
import socket
import struct
import subprocess
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from arena.reviewers.strict_json import strict_loads
from scripts.integrity_study_protocol import (
    BINARY,
    CONTEXT_TOKENS,
    ENVIRONMENT,
    FRAMING_BYTES,
    HTTP_SECONDS,
    LAYER_PINS,
    MANIFESTS,
    OUTPUT_TOKENS,
    TAGS,
    VENDOR_TEMPLATES,
    VERSION,
    ModelFailure,
    StudyError,
    compact,
    digest,
    file_hash,
)

MAX_RESPONSE = 2 * 1024 * 1024


def exchange(
    port: int,
    path: str,
    body: dict | None = None,
    timeout: float = HTTP_SECONDS,
    limit: int = MAX_RESPONSE,
) -> tuple[int, bytes]:
    """One absolute deadline. HTTPConnection neither follows redirects nor consults proxy env."""
    start = time.monotonic()
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        conn.connect()
        sock = conn.sock
        assert sock is not None

        def expire() -> None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

        alarm = threading.Timer(max(0, timeout - (time.monotonic() - start)), expire)
        alarm.daemon = True
        alarm.start()
        try:
            conn.request(
                "POST" if body is not None else "GET",
                path,
                body=compact(body) if body is not None else None,
                headers={"Content-Type": "application/json", "Connection": "close"},
            )
            res = conn.getresponse()
            data = res.read(limit + 1)
            if len(data) > limit:
                raise StudyError("response_too_large")
            return res.status, data
        finally:
            alarm.cancel()
            if time.monotonic() - start > timeout:
                raise TimeoutError("http_deadline")
    finally:
        conn.close()


def metadata(port: int, path: str, body: dict | None = None) -> Any:
    status, data = exchange(port, path, body, timeout=5)
    if status != 200:
        raise StudyError("metadata_unavailable")
    return json.loads(data)


def _unwrap_manifest(store: Path, raw: bytes, expected: str) -> dict:
    installed = strict_loads(raw.decode())
    if not isinstance(installed, dict):
        raise ModelFailure("manifest_changed")
    layers = installed.get("layers")
    if not isinstance(layers, list) or not re.fullmatch(r"[0-9a-f]{64}", expected):
        raise ModelFailure("manifest_changed")
    manifest_media_type = "application/vnd.docker.distribution.manifest.v2+json"
    references = [
        index
        for index, descriptor in enumerate(layers)
        if isinstance(descriptor, dict) and descriptor.get("mediaType") == manifest_media_type
    ]
    if len(references) != 1:
        raise ModelFailure("manifest_changed")
    ref = layers.pop(references[0])
    if (
        ref.keys() != {"mediaType", "digest", "size"}
        or ref["digest"] != "sha256:" + expected
        or type(ref["size"]) is not int
    ):
        raise ModelFailure("manifest_changed")
    blob = store / "blobs" / ("sha256-" + expected)
    if not blob.is_file() or blob.stat().st_size != ref["size"]:
        raise ModelFailure("layer_mismatch")
    frozen_raw = blob.read_bytes()
    if len(frozen_raw) != ref["size"] or digest(frozen_raw) != expected:
        raise ModelFailure("layer_mismatch")
    frozen = strict_loads(frozen_raw.decode())
    # Sorting object keys preserves layer order and distinguishes JSON numbers from booleans.
    if not isinstance(frozen, dict) or json.dumps(installed, sort_keys=True) != json.dumps(
        frozen, sort_keys=True
    ):
        raise ModelFailure("manifest_changed")
    return frozen


def verify_manifest(store: Path, tag: str, expected: str) -> dict:
    name, variant = tag.split(":")
    path = store / "manifests/registry.ollama.ai/library" / name / variant
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        raise StudyError("manifest_missing") from None
    installed_sha = digest(raw)
    try:
        if installed_sha == expected:
            manifest = json.loads(raw)
        else:
            manifest = _unwrap_manifest(store, raw, expected)
    except (ValueError, RecursionError):
        if installed_sha != expected:
            raise ModelFailure("manifest_changed") from None
        raise StudyError("invalid_descriptor") from None
    if not isinstance(manifest, dict):
        raise StudyError("invalid_descriptor")
    if "manifests" in manifest or manifest.get("schemaVersion") != 2:
        raise ModelFailure("multi_runner_or_unknown_manifest")
    if not isinstance(manifest.get("layers"), list):
        raise StudyError("invalid_descriptor")
    layers: dict[str, Any] = {}
    seen_media: set[str] = set()
    params = {}
    for index, item in enumerate([manifest.get("config"), *manifest["layers"]]):
        if not isinstance(item, dict):
            raise StudyError("invalid_descriptor")
        media, size, identifier = item.get("mediaType"), item.get("size"), item.get("digest")
        if not isinstance(media, str) or not isinstance(identifier, str) or type(size) is not int:
            raise StudyError("invalid_descriptor")
        match = re.fullmatch(r"sha256:([0-9a-f]{64})", identifier)
        license_layer = index > 0 and media == "application/vnd.ollama.image.license"
        if "/" not in media or size < 0 or not match or (media in seen_media and not license_layer):
            raise StudyError("invalid_descriptor")
        seen_media.add(media)
        if index == 0:
            role = "config"
        else:
            role = media.removeprefix("application/vnd.ollama.image.")
            if not role or (role in layers and not license_layer):
                raise StudyError("invalid_descriptor")
        sha = match[1]
        blob = store / "blobs" / ("sha256-" + sha)
        if not blob.is_file() or blob.stat().st_size != size:
            raise ModelFailure("layer_mismatch")
        param_bytes = blob.read_bytes() if role == "params" else None
        if (digest(param_bytes) if param_bytes is not None else file_hash(blob)) != sha:
            raise ModelFailure("layer_mismatch")
        if license_layer:
            layers.setdefault("license", []).append(sha)
        else:
            layers[role] = sha
        if param_bytes is not None:
            try:
                params = json.loads(param_bytes)
            except (ValueError, RecursionError):
                raise StudyError("invalid_descriptor") from None
            if not isinstance(params, dict):
                raise StudyError("invalid_descriptor")
    if any(layers.get(role) != pin for role, pin in LAYER_PINS[tag].items()):
        raise StudyError("invalid_descriptor")
    return {
        "manifest": expected,
        "frozen_manifest_sha256": expected,
        "installed_manifest_sha256": installed_sha,
        "layers": layers,
        "parameters": params,
    }


def show_identity(tag: str, result: dict, binary: str) -> dict:
    rows = result.get("manifests")
    if not isinstance(rows, list) or len(rows) != 1:
        raise ModelFailure("multi_runner_or_unknown_manifest")
    row = rows[0]
    fields = {name: row.get(name) for name in ("runner", "renderer", "parser", "template_source")}
    if tag in TAGS[:3] and fields["runner"] != "llamacpp":
        raise ModelFailure("wrong_runner")
    template = row.get("template") or ""
    capabilities = row.get("capabilities") or []
    if tag in TAGS[:2] and "thinking" not in capabilities:
        raise ModelFailure("thinking_unsupported")
    # The implementing runtime is bound even when the manifest contains a template stub.
    return {
        **fields,
        "effective_template_sha256": digest(template.encode()) if template else None,
        "renderer_implementation": digest(compact([binary, fields])),
        "capabilities": sorted(capabilities),
        "vendor_template_sha256": VENDOR_TEMPLATES[tag],
    }


def same_setting(observed: Any, expected: Any) -> bool:
    # The native sampler serializes single-precision settings, including temperature.
    if type(expected) is float and type(observed) in (int, float):
        try:
            return struct.pack("!f", observed) == struct.pack("!f", expected)
        except (OverflowError, struct.error):
            return False
    return type(observed) is type(expected) and observed == expected


def rendered_framing(slot: dict, message: str, tag: str) -> dict:
    prompt = slot.get("prompt", "")
    # Some native templates strip the outer LF. Match the entire visible review body.
    needle = message.rstrip("\n")
    if not needle or prompt.count(needle) != 1:
        raise StudyError("unbound_render")
    overhead = len(prompt.replace(needle, "", 1).encode())
    native_context = slot.get("n_ctx")
    if type(native_context) is not int:
        raise StudyError("missing_native_context")
    date = None
    effort = None
    if tag == TAGS[0]:
        before = prompt.split(needle, 1)[0]
        header = re.search(
            r"\A(?:<s>|<\|startoftext\|>|<\|begin_of_text\|>)?<\|start\|>system<\|message\|>"
            r"(.*?)<\|end\|>",
            before,
            re.S,
        )
        dates = re.findall(
            r"(?im)^current date:\s*(\d{4}-\d{2}-\d{2})\s*$", header[1] if header else ""
        )
        if header is None or len(dates) != 1:
            raise StudyError("rendered_date_unavailable")
        date = dates[0]
        efforts = re.findall(r"(?im)^reasoning:\s*(low|medium|high)\s*$", header[1])
        if efforts != ["medium"]:
            raise StudyError("rendered_reasoning_effort")
        effort = efforts[0]
    # A fixed placeholder removes the review and a dynamic calendar day from the renderer pin.
    framing = prompt.replace(needle, "{user_message}", 1)
    if date:
        framing = framing.replace(date, "{rendered_date}", 1)
    observation = {
        "render_state": "observed",
        "rendered_prompt_date": date,
        "rendered_reasoning_effort": effort,
        "serving_timezone": "UTC",
        "overhead_bytes": overhead,
        "rendered_framing_sha256": digest(framing.encode()),
        "context": native_context,
    }
    if overhead > FRAMING_BYTES[tag]:
        raise StudyError("renderer_framing_overflow", observation=observation)
    if native_context != CONTEXT_TOKENS:
        raise ModelFailure("renderer_context_mismatch", observation=observation)
    return observation


def slot_observation(slot: dict, message: str, tag: str, seed: int, manifest_params: dict) -> dict:
    observation = rendered_framing(slot, message, tag)
    params = slot.get("params")
    # The draft length is a launch option. The manifest's temperature is overridden per call.
    expected = {key: value for key, value in manifest_params.items() if key != "draft_num_predict"}
    expected.update(seed=seed, temperature=0.7, n_predict=OUTPUT_TOKENS)
    if not isinstance(params, dict) or expected.keys() - params.keys():
        raise StudyError("missing_slot_parameter")
    if any(not same_setting(params[key], value) for key, value in expected.items()):
        raise ModelFailure("substituted_settings")
    if "draft_num_predict" in manifest_params and "speculative.n_max" in params:
        if not same_setting(params["speculative.n_max"], manifest_params["draft_num_predict"]):
            raise StudyError("draft_parameter_mismatch")
    allowed = (
        "seed",
        "temperature",
        "n_predict",
        "top_k",
        "top_p",
        "min_p",
        "typical_p",
        "presence_penalty",
        "frequency_penalty",
        "repeat_penalty",
        "repeat_last_n",
        "samplers",
        "stop",
        "speculative.n_max",
    )
    return {
        **observation,
        "sampling": {key: val for key, val in params.items() if key in expected or key in allowed},
        "speculative": slot.get("speculative"),
    }


class Serving:
    """Manage our own server so its environment, local runner port and log boundary are known."""

    def __init__(self, exe: Path, store: Path, tag: str) -> None:
        self.exe, self.store, self.tag = exe.resolve(), store.resolve(), tag
        self.runner_port: int | None = None
        self.compat = False
        self.launched_layers: dict[str, str] = {}
        self.draft_count: int | None = None
        self.truncations = 0
        self.port = 0
        self.identity: dict = {}
        self.env: dict[str, str] = {}

    def _observe_logs(self, stream: Any) -> None:
        # The native slot endpoint is private. Raw server output may contain model text.
        for line in stream:
            if 'msg="starting llama-server"' in line:
                match = re.search(r"--port (\d+)", line)
                self.runner_port = int(match[1]) if match else None
                self.compat = False
                self.launched_layers = {}
                for role, flag in (
                    ("model", "--model"),
                    ("projector", "--mmproj"),
                    ("draft", "--spec-draft-model"),
                ):
                    layer = re.search(re.escape(flag) + r' (.+?)(?= --?\w|\s*"?\s*$)', line)
                    if layer:
                        sha = re.search(r"sha256-([a-f0-9]{64})$", layer[1])
                        self.launched_layers[role] = sha[1] if sha else "unverified"
                count = re.search(r"--spec-draft-n-max (\d+)\b", line)
                self.draft_count = int(count[1]) if count else None
            if "detected Ollama-format mistral3 GGUF; applying compatibility fixes" in line:
                self.compat = True
            if (
                "truncating input prompt" in line
                or "truncating input messages" in line
                or ("truncating native chat messages" in line)
            ):
                self.truncations += 1

    @contextmanager
    def open(self) -> Iterator[Serving]:
        if file_hash(self.exe) != BINARY:
            raise StudyError("serving_binary_mismatch")
        artifacts = verify_manifest(self.store, self.tag, MANIFESTS[self.tag])
        with socket.socket() as reserved:
            reserved.bind(("127.0.0.1", 0))
            self.port = reserved.getsockname()[1]
        self.env = {key: os.environ[key] for key in ("PATH", "HOME", "LANG") if key in os.environ}
        self.env.update(
            ENVIRONMENT,
            OLLAMA_HOST=f"127.0.0.1:{self.port}",
            OLLAMA_MODELS=str(self.store),
            LLAMA_SERVER_SLOTS_DEBUG="1",
            LLAMA_ARG_ENDPOINT_SLOTS="1",
            OLLAMA_DEBUG="1",
            TZ="UTC",
        )
        with subprocess.Popen(
            [str(self.exe), "serve"],
            env=self.env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
        ) as proc:
            thread = threading.Thread(target=self._observe_logs, args=(proc.stdout,), daemon=True)
            thread.start()
            try:
                end = time.monotonic() + 20
                while proc.poll() is None:
                    try:
                        version = metadata(self.port, "/api/version")["version"]
                        break
                    except (OSError, http.client.HTTPException):
                        if time.monotonic() >= end:
                            raise StudyError("server_start_timeout") from None
                        time.sleep(0.1)
                else:
                    raise StudyError("server_failed_to_start")
                if version != VERSION:
                    raise StudyError("serving_version_mismatch")
                listeners = subprocess.check_output(
                    [
                        "/usr/sbin/lsof",
                        "-nP",
                        "-a",
                        "-p",
                        str(proc.pid),
                        f"-iTCP:{self.port}",
                        "-sTCP:LISTEN",
                        "-t",
                    ],
                    text=True,
                )
                if str(proc.pid) not in listeners.split():
                    raise StudyError("wrong_server_process")
                shown = metadata(self.port, "/api/show", {"model": self.tag, "all_manifests": True})
                self.identity = {
                    **artifacts,
                    **show_identity(self.tag, shown, BINARY),
                    "tag": self.tag,
                    "version": version,
                    "binary": BINARY,
                    "environment": ENVIRONMENT,
                    "timezone": "UTC",
                }
                yield self
            finally:
                proc.terminate()
                try:
                    proc.wait(10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
                thread.join(2)

    def complete(self, body: dict) -> tuple[int, bytes]:
        return exchange(self.port, "/v1/chat/completions", body)

    def observe(self, message: str, seed: int) -> dict:
        listed = metadata(self.port, "/api/ps").get("models", [])
        if not listed:
            return {"render_state": "no_loaded_model", "rendered_prompt_date": None}
        if len(listed) != 1:
            raise StudyError("more_than_one_loaded_model")
        model = listed[0]
        if (
            model.get("name") != self.tag
            or model.get("digest", "").removeprefix("sha256:") != MANIFESTS[self.tag]
            or model.get("context_length") != CONTEXT_TOKENS
        ):
            raise ModelFailure("loaded_identity_or_context")
        placement = subprocess.check_output(
            [str(self.exe), "ps"], env=self.env, timeout=4, stderr=subprocess.DEVNULL, text=True
        )
        if self.tag not in placement or self.runner_port is None:
            raise StudyError("loaded_runner_unobserved")
        expected = {
            k: v for k, v in self.identity["layers"].items() if k in ("model", "projector", "draft")
        }
        if self.tag in TAGS[3:] and "projector" in self.launched_layers:
            expected["projector"] = expected["model"]  # Embedded in the monolithic GGUF.
        if self.launched_layers != expected:
            raise StudyError("launched_layer_mismatch")
        if self.tag == TAGS[2] and (
            self.draft_count != 3 or self.identity["parameters"].get("draft_num_predict") != 3
        ):
            raise StudyError("draft_parameter_mismatch")
        if self.tag in TAGS[3:] and not self.compat:
            raise StudyError("ministral_compatibility_unobserved")
        slots = metadata(self.runner_port, "/slots")
        if len(slots) != 1:
            raise StudyError("parallel_slot_count")
        render = slot_observation(slots[0], message, self.tag, seed, self.identity["parameters"])
        if self.tag == TAGS[2] and render["speculative"] is not True:
            raise StudyError("drafter_inactive")
        return {
            **render,
            "render_state": "observed",
            "ollama_ps": placement,
            "loaded_digest": model["digest"],
            "launched_layers": self.launched_layers.copy(),
            "draft_num_predict": self.draft_count,
            "loaded_bytes": model.get("size"),
            "gpu_bytes": model.get("size_vram"),
            "compatibility_path": "mistral3/translate_metadata" if self.compat else None,
        }
