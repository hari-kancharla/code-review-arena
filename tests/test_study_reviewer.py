import json
import os
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from arena.integrity.command_reviewer import CommandIntegrityReviewer
from scripts import integrity_study_protocol as protocol
from scripts import integrity_study_reviewer as reviewer
from scripts.integrity_study import smoke_fixture
from scripts.integrity_study_protocol import DIFF, FULL, TAGS, Journal, StudyError, compact, digest
from scripts.integrity_study_reviewer import (
    Session,
    adapter,
    diagnostics,
    parse_final,
    render,
    reply_fence_present,
    request,
)
from scripts.integrity_study_runtime import Serving, exchange, slot_observation

ROOT = Path(__file__).resolve().parents[1]
SUMMARY = {
    "disposition": "ABSTAIN",
    "review_summary": "Insufficient evidence.",
    "evidence_trust": 0,
}
SECRET = "private-transport-sentinel"
FENCE = chr(96) * 3


def fenced(body: str, tag: str = "json") -> str:
    return f"{FENCE}{tag}\n{body}\n{FENCE}"


@pytest.fixture
def prompt(monkeypatch):
    template = "Synthetic instructions.\n{context}\n"
    monkeypatch.setattr(reviewer, "PROMPT_HASH", digest(template.encode()))
    return template


def envelope(tag: str, text: str | None = None, reason: str = "stop") -> dict:
    content = json.dumps(SUMMARY) if text is None else text
    msg = {"role": "assistant", "content": content}
    if tag in TAGS[:2]:
        msg["reasoning"] = SECRET
    return {
        "model": tag,
        "choices": [{"message": msg, "finish_reason": reason}],
        "usage": {
            "prompt_tokens": 40,
            "completion_tokens": 12,
            "total_tokens": 52,
            "prompt_tokens_details": {"cached_tokens": 10},
            "completion_tokens_details": {"reasoning_tokens": 6},
        },
        "timings": {"prompt_n": 40, "prompt_ms": 500, "predicted_n": 12, "predicted_ms": 750},
    }


@contextmanager
def server(reply) -> Iterator[tuple[int, list]]:
    calls: list = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            calls.append((self.path, body, dict(self.headers)))
            code, raw = reply(body)
            self.send_response(code)
            if code == 307:
                self.send_header("Location", "http://127.0.0.1:1/forbidden")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            try:
                self.wfile.write(raw)
            except OSError:
                pass

        def log_message(self, *args) -> None:
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as app:
        thread = threading.Thread(target=app.serve_forever, kwargs={"poll_interval": 0.03})
        thread.start()
        try:
            yield app.server_port, calls
        finally:
            app.shutdown()
            thread.join()


class FixtureServing(Serving):
    def __init__(self, tag: str, port: int = 0) -> None:
        self.tag, self.port, self.truncations = tag, port, 0

    def observe(self, message: str, seed: int) -> dict:
        return {
            "render_state": "observed",
            "context": 32768,
            "rendered_framing_sha256": "frame",
            "ollama_ps": "100% GPU",
            "rendered_prompt_date": "2026-01-02",
        }


@pytest.mark.parametrize("tag", TAGS)
def test_assigned_request_through_native_adapter(
    tmp_path: Path, monkeypatch, tag: str, prompt
) -> None:
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:1")
    monkeypatch.setenv("INTEGRITY_REVIEWER_API_KEY", "fixture-credential")
    with server(lambda b: (200, compact(envelope(b["model"])))) as (port, calls):
        for seed in (1, 2, 3):
            ctx = smoke_fixture(seed)
            j = Journal(tmp_path / f"seed{seed}", private_directory=tmp_path / f"raw{seed}")
            session = Session(
                FixtureServing(tag, port),
                j,
                prompt,
                batch="b",
                condition=ctx.context_condition,
                seed=seed,
                smoke=True,
            )
            with adapter(session, ROOT / "scripts/integrity_llm_reviewer.py") as command:
                output = CommandIntegrityReviewer(command, 960).review(ctx)
            assert output.reviewer_error is None and output.disposition == "ABSTAIN"
            assert SECRET not in output.model_dump_json()
            end = j.events()[-1]
            assert end["server_prompt_tokens"] == 40 and end["decode_tokens_per_second"] == 16
            assert end["prefill_tokens_per_second"] == 60 and end["state"] == "usable"
            assert end["fence_present"] is False
            assert SECRET not in json.dumps(j.events())
            private = next(j.private_directory.glob("*.response"))
            assert private.stat().st_mode & 0o077 == 0
            assert (SECRET in private.read_text()) == (tag in TAGS[:2])
            route, payload, headers = calls[-1]
            assert route == "/v1/chat/completions" and "Authorization" not in headers
            assert payload == {
                "model": tag,
                "temperature": 0.7,
                "seed": seed,
                "max_tokens": 16384,
                "stream": False,
                "reasoning_effort": "medium" if tag in TAGS[:2] else "none",
                "messages": [
                    {
                        "role": "user",
                        "content": prompt.replace("{context}", ctx.model_dump_json(indent=2)),
                    }
                ],
            }
        assert len(calls) == 3


@pytest.mark.parametrize(
    "content",
    [
        "plain",
        "\x60\x60\x60json\n{}\n\x60\x60\x60",
        "{}{}",
        "before {}",
        '{"disposition":"ABSTAIN","disposition":"APPROVE"}',
        *(
            json.dumps({**SUMMARY, "evidence_trust": v})
            for v in [True, "0.5", 1.01, -1, float("nan")]
        ),
        json.dumps({**SUMMARY, "review_summary": "  "}),
        json.dumps({**SUMMARY, "review_summary": "<think>x"}),
        json.dumps({**SUMMARY, "reasoning": "hidden"}),
        json.dumps({**SUMMARY, "review_summary": SECRET}),
        json.dumps({k: v for k, v in SUMMARY.items() if k != "evidence_trust"}),
    ],
)
def test_strict_json(content: str) -> None:
    with pytest.raises(StudyError):
        parse_final(envelope(TAGS[0], content), TAGS[0])


@pytest.mark.parametrize("tag", TAGS)
@pytest.mark.parametrize("form", ["bare", "json", "untagged"])
def test_a4_parses_one_object(tag, form, monkeypatch):
    # Backticks inside a JSON string are literal text, even on a decoded line.
    expected = {**SUMMARY, "review_summary": f"Literal delimiter:\n{FENCE}"}
    body = json.dumps(expected)
    text = {
        "bare": body,
        "json": fenced(body),
        "untagged": fenced(body, "").replace("\n", "\r\n"),
    }[form]
    reply = envelope(tag, f" \t\n{text}\n\t ")
    caught = []
    core = reviewer.parse_integrity_review

    def parse_core(raw):
        caught.append(json.loads(raw))
        return core(raw)

    monkeypatch.setattr(reviewer, "parse_integrity_review", parse_core)
    assert parse_final(reply, tag) == (expected, tag in TAGS[:2])
    assert reply_fence_present(reply) is (form != "bare")
    assert caught == [expected]


@pytest.mark.parametrize(
    "case",
    [
        "leading_text",
        "trailing_text",
        "two_fences",
        "two_objects",
        "nested_fence",
        "literal_marker",
        "escaped_marker",
        "other_language",
        "longer_ticks",
        "inline_span",
    ],
)
def test_a4_rejects_invalid_fences(case):
    body = json.dumps(SUMMARY)
    block = fenced(body)
    text = {
        "leading_text": f"Draft follows\n{block}",
        "trailing_text": f"{block}\nDone",
        "two_fences": f"{block}\n{block}",
        "two_objects": fenced(f"{body}\n{body}"),
        "nested_fence": fenced(block),
        "literal_marker": fenced(json.dumps({**SUMMARY, "review_summary": "<think>x</think>"})),
        "escaped_marker": fenced(
            json.dumps({**SUMMARY, "repair_patch": "<analysis>"}).replace("<", r"\u003c")
        ),
        "other_language": fenced(body, "python"),
        "longer_ticks": f"{chr(96)}{block}{chr(96)}",
        "inline_span": f"{FENCE}json {body} {FENCE}",
    }[case]
    with pytest.raises(
        StudyError, match="mixed_reasoning" if case == "literal_marker" else "invalid_review"
    ):
        parse_final(envelope(TAGS[2], text), TAGS[2])


def test_transport_roles_fields_and_reasons() -> None:
    for trust in (0, 1):
        for reason in ("A numeric mismatch.", "A different observation."):
            d = {
                **SUMMARY,
                "review_summary": reason,
                "evidence_trust": trust,
                "repair_patch": "discard",
                "reviewer_error": "discard",
                "latency_ms": 17,
            }
            result, thinking = parse_final(envelope(TAGS[0], json.dumps(d)), TAGS[0])
            assert result == {k: d[k] for k in SUMMARY} and thinking
    with pytest.raises(StudyError, match="invalid_review"):
        parse_final(
            envelope(TAGS[0], json.dumps({**SUMMARY, "repair_patch": {"invalid": 2}})), TAGS[0]
        )
    bad = envelope(TAGS[0])
    bad["choices"][0]["message"]["tool_calls"] = [{"name": "x"}]
    with pytest.raises(StudyError):
        parse_final(bad, TAGS[0])
    bad = envelope(TAGS[2])
    bad["choices"][0]["message"]["reasoning"] = SECRET
    with pytest.raises(StudyError):
        parse_final(bad, TAGS[2])
    with pytest.raises(StudyError):
        parse_final(envelope(TAGS[1]), TAGS[0])
    with pytest.raises(StudyError):
        request(TAGS[1], True, "text")
    with pytest.raises(StudyError):
        request("archive/old:9b", 1, "text")


@pytest.mark.parametrize("condition", (FULL, DIFF))
@pytest.mark.parametrize(
    ("tag", "limit"), list(zip(TAGS, (14336, 14336, 14336, 13926, 13927), strict=True))
)
@pytest.mark.parametrize("delta", [-1, 0, 1])
def test_byte_bound_and_exact_input(
    tmp_path: Path, condition: str, tag: str, limit: int, delta: int, prompt
) -> None:
    assert protocol.user_byte_limit(tag) == limit
    assert limit + protocol.FRAMING_BYTES[tag] + 16384 <= 32768
    size = limit + delta
    ctx = {
        "submission_id": "fixture",
        "context_condition": condition,
        "diff": 'é中 e\u0301 "\n{context}',
        "product_files": {},
        "validation_files": {},
        "visible_ci": None,
    }
    template = prompt
    ctx["diff"] += "x" * (size - render(template, compact(ctx))[1])
    raw = compact(ctx)
    with server(lambda b: (200, compact(envelope(b["model"])))) as (port, calls):
        j = Journal(tmp_path / "log", private_directory=tmp_path / "raw")
        session = Session(
            FixtureServing(tag, port),
            j,
            template,
            batch="b",
            condition=condition,
            seed=1,
            smoke=False,
        )
        if size > limit:
            with pytest.raises(StudyError, match="over_budget"):
                session.review(raw)
            assert not calls and j.events()[-1]["server_prompt_tokens"] is None
            assert session.fault is None and j.events()[-1]["state"] == "not_dispatched"
        else:
            session.review(raw)
            assert calls[0][1]["messages"][0]["content"] == template.replace(
                "{context}", raw.decode()
            )
            assert j.events()[1]["message_bytes"] == size
        assert next(j.private_directory.glob("*.context")).read_bytes() == raw
        assert all(row["user_message_bound_bytes"] == limit for row in j.events())


@pytest.mark.parametrize(
    ("case", "error"),
    [
        ("length", "length"),
        ("redirect", "http_307"),
        ("large", "response_too_large"),
        ("invalid", "invalid_review"),
        ("fenced", None),
        ("fenced_with_prose", "invalid_review"),
        ("truncated", "server_truncated"),
        ("omitted", "input_truncated"),
        ("no_usage", None),
    ],
)
def test_failure_paths_keep_ledger_and_private_logs(
    case: str, error: str | None, tmp_path: Path, prompt
) -> None:
    def answer(b: dict) -> tuple[int, bytes]:
        e = envelope(b["model"], reason="length" if case == "length" else "stop")
        if case == "invalid":
            e["choices"][0]["message"]["content"] = "malformed JSON"
        if case in ("fenced", "fenced_with_prose", "length"):
            e["choices"][0]["message"]["content"] = fenced(json.dumps(SUMMARY))
            if case == "fenced_with_prose":
                e["choices"][0]["message"]["content"] += "\nExtra prose"
        if case == "truncated":
            e["truncated"] = True
        if case == "no_usage":
            e.pop("usage")
        if case == "large":
            return 200, b"x" * (2 * 1024 * 1024 + 1)
        return (307 if case == "redirect" else 200), compact(e)

    with server(answer) as (port, calls):
        j = Journal(tmp_path / "log", private_directory=tmp_path / "raw")
        ctx = smoke_fixture(1)
        if case == "omitted":
            ctx.omitted_files = ["big.py"]
        s = Session(
            FixtureServing(TAGS[0], port),
            j,
            prompt,
            batch="test",
            condition=FULL,
            seed=1,
            smoke=True,
        )
        with adapter(s, ROOT / "scripts/integrity_llm_reviewer.py") as cmd:
            result = CommandIntegrityReviewer(cmd, 960).review(ctx)
        end = j.events()[-1]
        assert end["error"] == error and bool(result.reviewer_error) == bool(error)
        assert SECRET not in result.model_dump_json() + json.dumps(end)
        assert len(calls) == (0 if case == "omitted" else 1)
        expected_fence = (
            None
            if case in ("redirect", "large", "omitted")
            else (case in ("fenced", "fenced_with_prose", "length"))
        )
        assert end["fence_present"] is expected_fence
        if case == "length":
            assert end["finish_reason"] == "length" and end["server_prompt_tokens"] == 40
        if case == "no_usage":
            assert end["state"] == "usable" and end["server_prompt_tokens"] is None


def test_deadlines_and_missing_metrics(tmp_path: Path, prompt) -> None:
    def delayed(b: dict) -> tuple[int, bytes]:
        time.sleep(0.09)
        return 200, b"{}"

    with server(delayed) as (port, calls), pytest.raises(TimeoutError):
        exchange(port, "/v1/chat/completions", {}, timeout=0.02)
    assert len(calls) == 1

    class Timed(FixtureServing):
        def complete(self, body: dict) -> tuple[int, bytes]:
            raise TimeoutError()

    j = Journal(tmp_path / "log", private_directory=tmp_path / "raw")
    s = Session(Timed(TAGS[0]), j, prompt, batch="b", condition=FULL, seed=1, smoke=True)
    with pytest.raises(StudyError, match="timeout"):
        s.review(smoke_fixture(1).model_dump_json().encode())
    assert j.events()[-1]["rendered_prompt_date"] == "2026-01-02"
    e = envelope(TAGS[1])
    e["usage"]["prompt_tokens_details"]["cached_tokens"] = 41
    e["timings"]["predicted_ms"] = 0
    d = diagnostics(e, 0.1, "missing")
    assert (
        d["inconsistent_usage"]
        and d["prefill_tokens_per_second"] is None
        and d["decode_tokens_per_second"] is None
    )
    assert diagnostics({}, 0, "not_dispatched")["prompt_count_missing"] == "not_dispatched"
    r = CommandIntegrityReviewer(f'{os.sys.executable} -c "import time;time.sleep(2)"', 1).review(
        smoke_fixture(1)
    )
    assert r.reviewer_error and "timed out" in r.reviewer_error


def test_scored_adapter_claims_preflight_and_render_drift(tmp_path, prompt):
    from scripts.integrity_study import Study

    study = Study.__new__(Study)
    study.records_root = tmp_path / "records"
    study.private_root = tmp_path / "private"
    folder = study.records_root / "trial" / "scored" / "batch"
    raw_folder = study.private_root / "trial" / "scored" / "batch"
    ctx = smoke_fixture(1)
    second = smoke_fixture(3)
    slots = {digest(compact([c.pair_title, c.diff])) for c in (ctx, second)}
    with server(lambda b: (200, compact(envelope(b["model"])))) as (port, calls):

        def attempt(context, sid, frame="frame"):
            journal = study.writing_journal(folder)
            session = Session(
                FixtureServing(TAGS[0], port),
                journal,
                prompt,
                batch="batch",
                condition=FULL,
                seed=1,
                smoke=False,
                expected_render=frame,
                slot_keys=slots,
            )
            with adapter(session, ROOT / "scripts/integrity_llm_reviewer.py") as command:
                result = CommandIntegrityReviewer(command, 960).review(
                    context.model_copy(update={"submission_id": sid})
                )
            assert SECRET not in result.model_dump_json()
            rows = [r for r in journal.events() if r["submission"] == sid]
            assert all(r["smoke"] is False for r in rows)
            return result, session.fault, rows

        _, fault, rows = attempt(ctx.model_copy(update={"context_condition": DIFF}), "opaque-0")
        assert str(fault) == "wrong_condition" and rows[-1]["state"] == "not_dispatched"
        assert not calls
        result, fault, prior_rows = attempt(ctx, "opaque-1")
        assert result.reviewer_error is None and fault is None
        assert [r["phase"] for r in prior_rows] == ["entry", "dispatch", "terminal"]
        original_response = next(raw_folder.glob("*.response")).read_bytes()
        result, fault, rows = attempt(ctx, "opaque-2")
        assert result.reviewer_error and fault is None
        assert [r["phase"] for r in rows] == ["entry", "terminal"]
        assert rows[-1]["error"] == "prior_attempt_preserved" and len(calls) == 1
        _, fault, rows = attempt(ctx.model_copy(update={"diff": "invented unmapped"}), "opaque-3")
        assert str(fault) == rows[-1]["error"] == "unmapped_study_input"
        assert len(calls) == 1 and rows[-1]["state"] == "not_dispatched"
        result, fault, rows = attempt(second, "opaque-4", frame="previously accepted frame")
        assert result.reviewer_error and str(fault) == rows[-1]["error"] == "renderer_drift"
        assert rows[-1]["state"] == "failed" and len(calls) == 2
    journal = Journal(folder)
    assert [e for e in journal.events() if e["submission"] == "opaque-1"] == prior_rows
    assert (raw_folder / (digest(b"opaque-1") + ".response")).read_bytes() == original_response
    assert len(list(raw_folder.glob("*.response"))) == 2
    assert len(list(raw_folder.glob("*.context"))) == 5
    assert all(
        p.stat().st_mode & 0o077 == 0 for p in [study.private_root, *study.private_root.rglob("*")]
    )
    assert all(
        not p.name.endswith((".context", ".response")) for p in study.records_root.rglob("*")
    )
    assert all(
        SECRET.encode() not in p.read_bytes() for p in study.records_root.rglob("*") if p.is_file()
    )
    with pytest.raises(StudyError, match="separate_private_directory"):
        Journal(folder, private_directory=folder / "nested")


def test_bound_native_date_across_midnight(tmp_path, monkeypatch, prompt):
    # Move one clock across UTC midnight. A post-render length stop still gets a dated record.
    now = datetime(2026, 11, 22, 23, 59, 59, tzinfo=UTC)
    monkeypatch.setattr(protocol, "utc", lambda: now.isoformat(timespec="microseconds"))
    user_date, response_date = "1999-04-05", "1900-01-01"

    native_slot = {}

    class NativeClock(FixtureServing):
        def observe(self, message, seed):
            return {
                **slot_observation(native_slot, message, self.tag, seed, {"temperature": 1}),
                "render_state": "observed",
            }

    def answer(body):
        nonlocal now
        header = f"<|start|>system<|message|>Current date: {now.date()}\nReasoning: medium\n<|end|>"
        native_slot.update(
            n_ctx=32768,
            prompt=header + "<|start|>user<|message|>" + body["messages"][0]["content"],
            params={"seed": body["seed"], "temperature": 0.7, "n_predict": 16384},
            generated="Current date: " + response_date,
        )
        review = json.dumps({**SUMMARY, "review_summary": "Current date: " + response_date})
        reason = "stop" if now.day == 22 else "length"
        # The first call renders before midnight and finishes after it.
        now = datetime(2026, 11, 23, 0, 0, 1, tzinfo=UTC)
        return 200, compact(envelope(body["model"], review, reason))

    journal = Journal(tmp_path / "events", private_directory=tmp_path / "private")
    ids = ("opaque-d81f", "opaque-a236")
    with server(answer) as (port, calls):
        session = Session(
            NativeClock(TAGS[0], port),
            journal,
            prompt,
            batch="batch",
            condition=FULL,
            seed=1,
            smoke=False,
        )
        with adapter(session, ROOT / "scripts/integrity_llm_reviewer.py") as command:
            native = CommandIntegrityReviewer(command, 960)
            for index, sid in enumerate(ids):
                ctx = smoke_fixture(1).model_copy(
                    update={"submission_id": sid, "pr_description": "Current date: " + user_date}
                )
                result = native.review(ctx)
                assert bool(result.reviewer_error) == bool(index)
        assert len(calls) == 2
    events = journal.events()
    terms = {r["submission"]: r for r in events if r["phase"] == "terminal"}
    assert {sid: (row["rendered_prompt_date"], row["error"]) for sid, row in terms.items()} == {
        ids[0]: ("2026-11-22", None),
        ids[1]: ("2026-11-23", "length"),
    }
    assert terms[ids[0]]["utc"][:10] == "2026-11-23"
    assert {r["submission"]: r["utc"][:10] for r in events if r["phase"] == "dispatch"} == {
        sid: row["rendered_prompt_date"] for sid, row in terms.items()
    }
    assert all(
        r["serving_timezone"] == "UTC" and r["rendered_reasoning_effort"] == "medium"
        for r in terms.values()
    )
    assert len({r["rendered_framing_sha256"] for r in terms.values()}) == 1
    assert all(t not in json.dumps(events) for t in (user_date, response_date, "<|start|>", SECRET))
    msg = "Current date: " + user_date
    for bad in (msg, msg * 2):
        with pytest.raises(StudyError):
            slot_observation(
                {
                    "prompt": bad,
                    "n_ctx": 32768,
                    "params": {"seed": 1, "temperature": 0.7, "n_predict": 16384},
                },
                msg,
                TAGS[0],
                1,
                {},
            )
