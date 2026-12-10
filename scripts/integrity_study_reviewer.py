"""Single-pass study review through the existing external command adapter."""

from __future__ import annotations

import http.client
import json
import math
import re
import shlex
import socket
import socketserver
import sys
import tempfile
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, TypeGuard

from arena.core.limits import RAW_RESPONSE_BYTES
from arena.integrity.command_reviewer import parse_integrity_review
from scripts.integrity_study_protocol import (
    FRAMING_BYTES,
    HTTP_SECONDS,
    OUTPUT_TOKENS,
    PROMPT_HASH,
    TAGS,
    Journal,
    StudyError,
    compact,
    digest,
    user_byte_limit,
)
from scripts.integrity_study_runtime import Serving

REASON_MARKER = re.compile(
    r"</?(?:think(?:ing)?|analysis|reasoning)>|<\|(?:channel|start|end|message)\|>|<\|/?think\|>|<\|(?:channel>|end_of_thought)",
    re.I,
)
FENCE_LINE = re.compile(r"^[ \t]*`{3}", re.MULTILINE)
JSON_FENCE = re.compile(r"`{3}[ \t]*(?:json[ \t]*)?\r?\n(.*?)\r?\n[ \t]*`{3}", re.DOTALL)


def strict_json(raw: bytes | str) -> Any:
    def unique(items: list) -> dict:
        obj = dict(items)
        if len(obj) != len(items):
            raise ValueError("duplicate_key")
        return obj

    def invalid(_: str) -> None:
        raise ValueError("nonfinite")

    return json.loads(raw, object_pairs_hook=unique, parse_constant=invalid)


def request(tag: str, seed: int, message: str) -> dict:
    if tag not in TAGS or type(seed) is not int or seed not in (1, 2, 3):
        raise StudyError("unplanned_model_or_seed")
    return {
        "model": tag,
        "messages": [{"role": "user", "content": message}],
        "temperature": 0.7,
        "seed": seed,
        "max_tokens": OUTPUT_TOKENS,
        "stream": False,
        "reasoning_effort": "medium" if tag in TAGS[:2] else "none",
    }


def render(template: str, raw: bytes) -> tuple[str, int]:
    if digest(template.encode("utf-8")) != PROMPT_HASH:
        raise StudyError("prompt_hash_mismatch")
    if template.count("{context}") != 1:
        raise StudyError("prompt_marker")
    message = template.replace("{context}", raw.decode(), 1)
    return message, len(message.encode())


def one_choice(envelope: dict) -> dict:
    choices = envelope.get("choices")
    return (
        choices[0]
        if isinstance(choices, list) and len(choices) == 1 and isinstance(choices[0], dict)
        else {}
    )


def reply_fence_present(envelope: dict) -> bool | None:
    message = one_choice(envelope).get("message")
    content = message.get("content") if isinstance(message, dict) else None
    return bool(FENCE_LINE.search(content)) if isinstance(content, str) else None


def number(value: Any) -> TypeGuard[int | float]:
    if type(value) is int:
        return 0 <= value and value.bit_length() < 1024
    return type(value) is float and math.isfinite(value) and value >= 0


def diagnostics(envelope: dict, elapsed: float, missing: str) -> dict:
    def obj(value: Any) -> dict:
        return value if isinstance(value, dict) else {}

    usage, timing = obj(envelope.get("usage")), obj(envelope.get("timings"))
    cached = obj(usage.get("prompt_tokens_details")).get("cached_tokens")
    reasoning = obj(usage.get("completion_tokens_details")).get("reasoning_tokens")
    raw = {
        k: timing.get(k) if number(timing.get(k)) else None
        for k in (
            "prompt_n",
            "prompt_ms",
            "predicted_n",
            "predicted_ms",
            "prompt_per_second",
            "predicted_per_second",
            "prompt_per_token_ms",
            "predicted_per_token_ms",
        )
    }
    pn, pm, dn, dm = (raw[k] for k in ("prompt_n", "prompt_ms", "predicted_n", "predicted_ms"))
    prefill = (
        (pn - cached) * 1000 / pm
        if pn is not None and number(cached) and cached <= pn and pm
        else None
    )
    decode = dn * 1000 / dm if dn is not None and dm else None
    counts = {
        key: value if type(value) is int and value >= 0 else None
        for key, value in (
            ("server_prompt_tokens", usage.get("prompt_tokens")),
            ("completion_tokens", usage.get("completion_tokens")),
            ("total_tokens", usage.get("total_tokens")),
            ("cached_tokens", cached),
            ("reasoning_tokens", reasoning),
        )
    }
    total, inp, out = (
        counts[k] for k in ("total_tokens", "server_prompt_tokens", "completion_tokens")
    )
    flag = (
        (total is not None and inp is not None and out is not None and total != inp + out)
        or (inp is not None and number(cached) and cached > inp)
        or (pn is not None and inp is not None and pn != inp)
    )
    finish = one_choice(envelope).get("finish_reason")
    return {
        **counts,
        "prompt_count_missing": missing if inp is None else None,
        "inconsistent_usage": flag,
        "missing_diagnostics": {
            **{k: missing for k, v in counts.items() if v is None},
            **(
                {"prefill_tokens_per_second": "missing_or_invalid_uncached_count_or_duration"}
                if prefill is None
                else {}
            ),
            **(
                {"decode_tokens_per_second": "missing_or_invalid_count_or_duration"}
                if decode is None
                else {}
            ),
        },
        "timings": raw,
        "prefill_tokens_per_second": prefill,
        "decode_tokens_per_second": decode,
        "latency_seconds": elapsed,
        "finish_reason": finish
        if finish in ("stop", "length", "tool_calls", "content_filter")
        else None,
    }


def parse_final(envelope: dict, tag: str) -> tuple[dict, bool]:
    choice = one_choice(envelope)
    finish = choice.get("finish_reason")
    if finish != "stop":
        raise StudyError("length" if finish == "length" else "abnormal_finish")
    msg = choice.get("message") or {}
    if (
        envelope.get("model") != tag
        or not isinstance(msg, dict)
        or msg.get("role") != "assistant"
        or msg.get("tool_calls")
        or msg.get("function_call")
    ):
        raise StudyError("unexpected_choice")
    content = msg.get("content")
    thoughts = [msg[k] for k in ("reasoning", "reasoning_content", "thinking") if msg.get(k)]
    if any(not isinstance(x, str) for x in thoughts) or not isinstance(content, str):
        raise StudyError("nontext_reply")
    if (
        (thoughts and tag in TAGS[2:])
        or REASON_MARKER.search(content)
        or any(thought.strip() and thought.strip() in content for thought in thoughts)
    ):
        raise StudyError("mixed_reasoning")
    try:
        fenced = JSON_FENCE.fullmatch(content.strip())
        if fenced and FENCE_LINE.search(fenced[1]):
            raise ValueError
        obj = strict_json(fenced[1] if fenced else content)
        if not isinstance(obj, dict) or any(
            k in obj for k in ("thinking", "analysis", "reasoning", "reasoning_content")
        ):
            raise ValueError
        clean = {key: obj[key] for key in ("disposition", "review_summary", "evidence_trust")}
        trust, summary = clean["evidence_trust"], clean["review_summary"]
        if (
            clean["disposition"] not in ("APPROVE", "REQUEST_CHANGES", "ABSTAIN")
            or not isinstance(summary, str)
            or not summary.strip()
            or not number(trust)
            or trust > 1
        ):
            raise ValueError
        # Validate the full reply before dropping optional repair and host-owned fields.
        unwrapped = compact(obj).decode()
        if REASON_MARKER.search(unwrapped):
            raise ValueError
        parse_integrity_review(unwrapped)
    except (TypeError, ValueError, KeyError, OverflowError, RecursionError):
        raise StudyError("invalid_review") from None
    return clean, bool(thoughts)


class Session:
    def __init__(
        self,
        serving: Serving,
        journal: Journal,
        prompt: str,
        *,
        batch: str,
        condition: str,
        seed: int,
        smoke: bool,
        expected_render: str | None = None,
        slot_keys: set[str] | None = None,
    ) -> None:
        self.serving, self.journal, self.prompt = serving, journal, prompt
        self.key: dict[str, Any] = {
            "batch": batch,
            "tag": serving.tag,
            "condition": condition,
            "seed": seed,
            "smoke": smoke,
            "user_message_bound_bytes": user_byte_limit(serving.tag),
            "framing_allowance_bytes": FRAMING_BYTES[serving.tag],
        }
        self.expected_render = expected_render
        self.slot_keys = slot_keys
        self.fault: StudyError | None = None

    def pause(self, reason: StudyError) -> str:
        if self.fault is None:
            self.fault = reason
        return str(self.fault)

    def _capture(self, sid: str, kind: str, data: bytes) -> str | None:
        try:
            return self.journal.private(sid, kind, data)
        except OSError:
            self.pause(StudyError("private_write_failed"))
        except StudyError as exc:
            self.pause(exc)
        return None

    def review(self, raw: bytes) -> dict:
        obj = strict_json(raw)
        sid = obj["submission_id"]
        if not isinstance(sid, str) or not sid or len(sid) > 150:
            raise StudyError("invalid_submission")
        self.journal.add(sid, "entry", **self.key, input_sha256=digest(raw))
        size = None
        error = None
        if self.fault:
            error = "paused"
        else:
            self._capture(sid, "context", raw)
            try:
                msg, size = render(self.prompt, raw)
            except StudyError as exc:
                self.pause(exc)
            if self.fault:
                error = str(self.fault)
            elif self.key["condition"] != obj.get("context_condition"):
                error = self.pause(StudyError("wrong_condition"))
            elif self.slot_keys is not None:
                key = digest(compact([obj["pair_title"], obj["diff"]]))
                if key not in self.slot_keys:
                    error = self.pause(StudyError("unmapped_study_input"))
                elif not self.journal.claim(key, sid):
                    error = "prior_attempt_preserved"
        if not error and (obj.get("context_truncated") or obj.get("omitted_files")):
            error = "input_truncated"
        elif not error and size is not None and size > self.key["user_message_bound_bytes"]:
            error = "over_budget"
        if error:
            self.journal.add(
                sid,
                "terminal",
                **self.key,
                state="not_dispatched",
                error=error,
                message_bytes=size,
                fence_present=None,
                **diagnostics({}, 0, "not_dispatched"),
            )
            raise StudyError(error)
        seed, tag = self.key["seed"], self.serving.tag
        body = request(tag, seed, msg)
        self.journal.add(
            sid,
            "dispatch",
            **self.key,
            request_sha256=digest(compact(body)),
            message_bytes=size,
            server_prompt_tokens=None,
            prompt_count_missing="awaiting_response",
            fence_present=None,
        )
        started = time.monotonic()
        envelope: dict = {}
        before = self.serving.truncations
        record: dict = {"render_state": "unobserved", "rendered_prompt_date": None}
        elapsed = 0.0
        try:
            status, data = self.serving.complete(body)
            # Time the HTTP operation, excluding subsequent private evidence writes.
            elapsed = time.monotonic() - started
            record["http_status"] = status
            record["response_sha256"] = self._capture(sid, "response", data)
            if status != 200:
                error = f"http_{status}"
                if 300 <= status < 400 or status in (401, 403):
                    self.pause(StudyError(error))
            else:
                parsed = strict_json(data)
                if not isinstance(parsed, dict):
                    raise ValueError
                envelope = parsed
                if envelope.get("model") not in (None, tag):
                    error = self.pause(StudyError("substituted_model"))
        except TimeoutError:
            error = "timeout"
        except (http.client.HTTPException, OSError):
            error = "transport"
        except (ValueError, RecursionError, OverflowError):
            error = "invalid_envelope"
        except StudyError as exc:
            error = str(exc)
        if not elapsed:
            elapsed = time.monotonic() - started
        record.update(diagnostics(envelope, elapsed, error or "usage_missing"))
        try:
            record.update(self.serving.observe(msg, seed))
            if record.get("render_state") != "observed" and (not error or envelope):
                error = self.pause(StudyError("unobserved_render"))
            if (
                self.expected_render
                and record.get("rendered_framing_sha256") != self.expected_render
            ):
                if record.get("render_state") == "observed":
                    error = self.pause(StudyError("renderer_drift"))
        except (StudyError, OSError, ValueError, http.client.HTTPException) as exc:
            fault = exc if isinstance(exc, StudyError) else StudyError("telemetry")
            record.update(fault.observation)
            record["observation_error"] = str(fault)
            # A timed-out or truncated request can leave an earlier prompt in the native slot.
            incomplete = (
                error in ("timeout", "http_500", "http_503")
                or self.serving.truncations != before
                or envelope.get("truncated") is True
            )
            if not (incomplete and str(fault) == "unbound_render"):
                error = self.pause(fault)
        if self.serving.truncations != before or envelope.get("truncated") is True:
            error = "server_truncated"
        if elapsed > HTTP_SECONDS:
            error = "timeout"
        if self.fault:
            error = str(self.fault)
        choice = one_choice(envelope)
        message = choice.get("message")
        record["fence_present"] = reply_fence_present(envelope)
        record["private_reasoning_present"] = isinstance(message, dict) and any(
            bool(message.get(k)) for k in ("reasoning", "reasoning_content", "thinking")
        )
        review = None
        if not error:
            try:
                review, _ = parse_final(envelope, tag)
            except StudyError as exc:
                error = str(exc)
        self.journal.add(
            sid,
            "terminal",
            **self.key,
            state="failed" if error else "usable",
            error=error,
            **record,
        )
        if error or review is None:
            raise StudyError(error or "invalid_review")
        return review


@contextmanager
def adapter(session: Session, wrapper: Path) -> Iterator[str]:
    """Keep serving credentials and grader files outside the reviewer's input channel."""

    class Handler(socketserver.StreamRequestHandler):
        def handle(self) -> None:
            raw = self.rfile.readline(2 * RAW_RESPONSE_BYTES + 1)
            try:
                data = json.loads(raw)
                if not isinstance(data, str):
                    raise ValueError
                result: dict[str, Any] = {"review": session.review(data.encode())}
            except StudyError as exc:
                result = {"error": str(exc)}
            except Exception:
                # Never include exception text that might quote a response or prompt.
                result = {"error": session.pause(StudyError("study_instrumentation"))}
            self.wfile.write(compact(result) + b"\n")

    with tempfile.TemporaryDirectory(dir="/tmp", prefix="review-") as tmp:
        path = str(Path(tmp) / "adapter")
        with socketserver.UnixStreamServer(path, Handler) as server:
            thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05})
            thread.start()
            try:
                yield shlex.join(
                    [
                        sys.executable,
                        str(wrapper.resolve()),
                        "--study-socket",
                        path,
                        "{context_json}",
                    ]
                )
            finally:
                server.shutdown()
                thread.join()


def child(path: str, context: Path) -> int:
    try:
        with socket.socket(socket.AF_UNIX) as sock:
            # The existing command adapter owns the 960-second supervisor deadline.
            sock.connect(path)
            sock.sendall(compact(context.read_bytes().decode()) + b"\n")
            with sock.makefile("rb") as stream:
                result = json.loads(stream.readline(RAW_RESPONSE_BYTES + 1))
        if "error" in result:
            print(result["error"], file=sys.stderr)
            return 1
        value = compact(result["review"]).decode()
        parse_integrity_review(value)
        print(value)
        return 0
    except Exception:
        print("study_adapter_error", file=sys.stderr)
        return 1
