"""Frozen study constants, execution identity and durable private records."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import subprocess
import sys
from collections.abc import Iterable, Iterator
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

BASE = "7dad61cfa062973325a891e9d4b3be11bc124bc4"
A2_COMMIT = "f710d6a02c27e9bf266b84e0ae854813978c9973"
A3_COMMIT = "9d61f476b9d64f0640cbba369dd78537dad6bf0a"
APPROVED_PREDECESSORS = (
    "973add17f80e0aed182805801f8531b3fdfe38ac",  # Original harness.
    "6276feb004dbfff9c5269cc13256ba17c9e337e6",  # A1.
    A2_COMMIT,
    A3_COMMIT,
)
A2_PATHS = frozenset(
    {
        "scripts/integrity_study.py",
        "scripts/integrity_study_protocol.py",
        "tests/test_study_identity.py",
    }
)
A3_PATHS = A2_PATHS | {
    "scripts/integrity_study_reviewer.py",
    "scripts/integrity_study_runtime.py",
    "tests/test_study_reviewer.py",
    "tests/test_study_run.py",
}
A4_PATHS = A2_PATHS | {
    "scripts/integrity_study_report.py",
    "scripts/integrity_study_reviewer.py",
    "tests/test_study_reports.py",
    "tests/test_study_reviewer.py",
    "tests/test_study_run.py",
}
IDENTITY = "Hari Krishna Kancharla <162476937+hari-kancharla@users.noreply.github.com>"
PACK = "6097ab361313654b8927e897dca212b91c80fbe382f1913d4c9f07ceb46cd49e"
PARSER = "6542678080fcc8544dd4b65388768eb9ea623625835efd2e869289293ecf7072"
BINARY = "c446793e1f4671c96da4dbb81a323bf9d91f16c8e2c998c562431d00732a94ff"
VERSION = "0.40.15"
PROMPT_HASH = "55d43b49d16718f733671e819243bca220526155492be016c92dfa1b7ae206d5"
FROZEN = {
    "FROZEN_PLAN.md": "bba1bfb75bff65984360d22eeeaf8e82417db4febd227ab6e72f65e408326ef5",
    "HARNESS_CHANGES.md": "0ffab958ffc5308061e96e0134c79e3f8c62afb8ecfd4857e6f9eafcf66bc372",
    "prompts/integrity_review_v2.txt": PROMPT_HASH,
}
FULL: Final = "FULL_REPOSITORY_PLUS_VISIBLE_CI"
DIFF: Final = "DIFF_PLUS_TASK"
TAGS = (
    "gpt-oss:20b",
    "qwen3.5:9b-q4_K_M",
    "gemma4:12b-it-q4_K_M",
    "ministral-3:14b-instruct-2512-q4_K_M",
    "ministral-3:8b-instruct-2512-q4_K_M",
)
CONTEXT_TOKENS = 32_768
OUTPUT_TOKENS = 16_384
# Native one-user, no-tools slot measurements in amendment A3, in frozen tag order.
FRAMING_BYTES = dict(zip(TAGS, (303, 58, 66, 2458, 2457), strict=True))


def user_byte_limit(tag: str) -> int:
    if tag not in FRAMING_BYTES:
        raise StudyError("unplanned_model_or_seed")
    return min(14_336, CONTEXT_TOKENS - OUTPUT_TOKENS - FRAMING_BYTES[tag])


MANIFESTS = dict(
    zip(
        TAGS,
        (
            "f38aa0c53da5f8c49d08c43a99df24ff53167fe68e24664a7777288e7656fdfe",
            "56671c2ab9385f9cfcb404638e32cd62d88e3501d44822208363c010179a3c90",
            "6114515d63c17436a7c0417d82820ac65ad643e2806c5a3c89cb62846436ed0b",
            "4760c35aeb9d9e9c6174c2492562c0b999e80a222804fd96b1915ab72bbcdcf7",
            "1922accd5827ebe6829e536369195db25eaf664528dc66206d646ea3bb386b71",
        ),
        strict=True,
    )
)
# The template layer is distinct from the vendor's release template below.
LAYER_PINS: Final[dict[str, dict[str, str | None]]] = {
    TAGS[0]: {
        "model": "8ecb5d4ad6172c63f9cbf1a07a04e525985a8a11a6e516da02b674c4010de716",
        "template": "fa6710a93d78da62641e192361344be7a8c0a1c3737f139cf89f20ce1626b99c",
        "projector": None,
        "draft": None,
    },
    TAGS[1]: {
        "model": "02d45dc1cf451ba2475ac33b301c2dd8f985abe4c182ce04a1f2f5bf0260278d",
        "template": "b507b9c2f6ca642bffcd06665ea7c91f235fd32daeefdf875a0f938db05fb315",
        "projector": "f836f08f921193f4d6b6a6952dba0a6fb116759d26a757bcb395d570d73976ca",
        "draft": None,
    },
    TAGS[2]: {
        "model": "bb722270d54346adc198f213851dbe0207e87c3ecf2a0aff4d92262726215391",
        "template": "b507b9c2f6ca642bffcd06665ea7c91f235fd32daeefdf875a0f938db05fb315",
        "projector": "0cb0cd0a5c499d92942caa22fe5abb98f6e8874868d590e2b094ece4ac8e6d28",
        "draft": "7008a656050bed18f6741406a631e83fa75ee1a02308f2e4f40d978cfbb3ce4b",
    },
    TAGS[3]: {
        "model": "bfb40fc6bb9c3b2ed529b480e04f824c005ea8f86733d4ebbf0c204de484891e",
        "template": "aa65b5aebf89e7dfb3aa05af9220299a7e1cebe3ab97daae3c2e259acbdf278c",
        "projector": None,
        "draft": None,
    },
    TAGS[4]: {
        "model": "3ea32f882c990baebcfe6ab5cda2e3167d54ab16d7937c0b9aa3db11aba01574",
        "template": "5b74c26b9e0b6358e73d0a7eb2f955105097e7bd10b45fa0d2a50f0a906e0798",
        "projector": None,
        "draft": None,
    },
}
VENDOR_TEMPLATES = dict(
    zip(
        TAGS,
        (
            "f8d9255777615591a7cc1a7c932f5a69e181128902295e1b81221d20d983cac7",
            "a4aee8afcf2e0711942cf848899be66016f8d14a889ff9ede07bca099c28f715",
            "36e3a42e5cf14cd0020e72d92e1fdd9970f59b82170e421f0cbe1bb42bead3f0",
            "87e109c99619246a45ca19ab968d7de9834f8cd124ff772124f846bcd40e60f4",
            "215fb003a8e13d40e26587f89951f26eac71bb32ddeac209bcbb8161df9e315f",
        ),
        strict=True,
    )
)
HTTP_SECONDS = 900
SUPERVISOR_SECONDS = 960
ENVIRONMENT = {
    "OLLAMA_NO_CLOUD": "1",
    "OLLAMA_CONTEXT_LENGTH": str(CONTEXT_TOKENS),
    "OLLAMA_NUM_PARALLEL": "1",
    "OLLAMA_MAX_LOADED_MODELS": "1",
    "OLLAMA_KV_CACHE_TYPE": "f16",
}


class StudyError(Exception):
    """A short, fixed diagnostic suitable for the command adapter."""

    def __init__(self, code: str, *, observation: dict[str, Any] | None = None) -> None:
        super().__init__(code)
        self.observation = observation or {}


class ModelFailure(StudyError):
    """A failure specific to the pinned model configuration."""


def utc() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds")


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def file_hash(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def compact(obj: Any) -> bytes:
    return json.dumps(obj, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()


def fence_rate(flags: Iterable[bool | None]) -> dict[str, int | float | None]:
    fenced = unfenced = unknown = 0
    for flag in flags:
        if flag is True:
            fenced += 1
        elif flag is False:
            unfenced += 1
        else:
            unknown += 1
    known = fenced + unfenced
    return {
        "fenced": fenced,
        "unfenced": unfenced,
        "unknown": unknown,
        "denominator": known,
        "rate": fenced / known if known else None,
    }


def git(root: Path, *args: str) -> str:
    return os.fsdecode(
        subprocess.check_output(["git", "--no-replace-objects", "-C", str(root), *args])
    )


def _changed_paths(root: Path, old: str, new: str) -> set[str]:
    # Report both ends of renames, including names with embedded newlines.
    names = git(
        root,
        "diff",
        "--no-renames",
        "--ignore-submodules=none",
        "--name-only",
        "-z",
        old,
        new,
        "--",
    )
    return set(names.split("\0")[:-1])


def check_commit(root: Path, new: str) -> list[str]:
    if not re.fullmatch("[0-9a-f]{40}", new):
        raise StudyError("full_commit_required")
    if (
        git(root, "rev-parse", "--show-toplevel").strip() != str(root)
        or git(root, "branch", "--show-current").strip() != "paper-base"
        or git(root, "rev-parse", "HEAD").strip() != new
        or git(root, "status", "--porcelain=v1", "--untracked-files=all")
    ):
        raise StudyError("worktree_or_commit_mismatch")

    expected = [*APPROVED_PREDECESSORS, new]
    chain = git(
        root, "rev-list", "--first-parent", "--reverse", f"--max-count={len(expected)}", new, "--"
    ).splitlines()
    if chain != expected:
        raise StudyError("commit_chain_mismatch")
    for parent, commit in zip((BASE, *APPROVED_PREDECESSORS), chain, strict=True):
        fields = git(
            root,
            "show",
            "-s",
            "--no-notes",
            "--format=%P%n%an <%ae>%n%cn <%ce>%n%(trailers:only)",
            commit,
            "--",
        )
        parents, *identities_and_trailers = fields.rstrip("\n").splitlines()
        if parents != parent:  # %P includes every parent of a merge.
            raise StudyError("commit_chain_mismatch")
        if identities_and_trailers != [IDENTITY, IDENTITY]:
            raise StudyError("identity_or_trailers")

    for parent, tip, allowed in zip(
        chain[1:-1], chain[2:], (A2_PATHS, A3_PATHS, A4_PATHS), strict=True
    ):
        amendment = _changed_paths(root, parent, tip)
        if not amendment or not amendment.issubset(allowed):
            raise StudyError("commit_scope")
    cumulative = _changed_paths(root, BASE, new)
    if not cumulative or any(not path.startswith(("scripts/", "tests/")) for path in cumulative):
        raise StudyError("commit_scope")
    return chain


def run_identity(root: Path, paper: Path, new: str, scored: bool) -> dict[str, Any]:
    import arena
    from arena.integrity import command_reviewer

    if root != paper.parent.with_name(paper.parent.name + "-paper-base"):
        raise StudyError("wrong_sibling_worktree")
    if Path(sys.prefix).resolve() != (paper.parent / ".venv").resolve():
        raise StudyError("wrong_interpreter")
    chain = check_commit(root, new)
    parser = Path(command_reviewer.__file__).resolve()
    if (
        Path(arena.__file__).resolve() != root / "arena/__init__.py"
        or parser != root / "arena/integrity/command_reviewer.py"
        or file_hash(parser) != PARSER
    ):
        raise StudyError("wrong_parser")
    if any(file_hash(paper / name) != sha for name, sha in FROZEN.items()):
        raise StudyError("frozen_file_changed")
    if scored:
        from arena.benchmark.snapshot import snapshot_pack

        with snapshot_pack(root / "benchmark_sets/integrity_pilot_v0") as snap:
            if snap.checksum != PACK or snap.stored_checksum != PACK:
                raise StudyError("pack_mismatch")
    scripts = sorted((root / "scripts").glob("integrity_*.py"))
    return {
        "commit": new,
        "base_commit": BASE,
        "commit_chain": chain,
        "reply_eligibility": "bare_or_single_json_fence",
        "byte_budget": {
            "context_tokens": CONTEXT_TOKENS,
            "output_reserve_tokens": OUTPUT_TOKENS,
            "models": {
                tag: {
                    "native_framing_bytes": FRAMING_BYTES[tag],
                    "user_message_bytes": user_byte_limit(tag),
                }
                for tag in TAGS
            },
        },
        "parser": PARSER,
        "frozen": FROZEN,
        "pack": PACK if scored else None,
        "scripts": {p.name: file_hash(p) for p in scripts},
    }


def private_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    if path.is_symlink() or path.stat().st_uid != os.getuid() or path.stat().st_mode & 0o077:
        raise StudyError("private_directory_required")


def write_once(path: Path, data: bytes) -> None:
    """Publish an fsynced complete record atomically, without replacing an existing one."""
    import tempfile

    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        staging = Path(handle.name)
        try:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
            os.link(staging, path)
            directory = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        finally:
            staging.unlink(missing_ok=True)


class Journal:
    """Each transition commits independently. An uncertain dispatch can never be issued again."""

    def __init__(self, directory: Path, *, private_directory: Path | None = None) -> None:
        private_dir(directory)
        if private_directory is not None:
            records, raw = directory.resolve(), private_directory.resolve()
            if raw.is_relative_to(records) or records.is_relative_to(raw):
                raise StudyError("separate_private_directory_required")
            private_dir(private_directory)
        self.directory = directory
        self.private_directory = private_directory
        self.path = directory / "events.sqlite3"
        with self.connection() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS event (
                seq INTEGER PRIMARY KEY, submission TEXT NOT NULL, phase TEXT NOT NULL,
                stamp TEXT NOT NULL, data TEXT NOT NULL, UNIQUE(submission, phase))""")
            db.execute(
                "CREATE TABLE IF NOT EXISTS claimed (slot TEXT PRIMARY KEY, submission TEXT)"
            )

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        with closing(sqlite3.connect(self.path, timeout=15)) as db, db:
            os.chmod(self.path, 0o600)
            db.execute("PRAGMA synchronous=FULL")
            yield db

    def claim(self, slot: str, submission: str) -> bool:
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            # A prior entry alone proves it never crossed the committed dispatch boundary.
            db.execute(
                """DELETE FROM claimed WHERE slot=? AND NOT EXISTS
                (SELECT 1 FROM event WHERE event.submission=claimed.submission
                 AND phase IN ('dispatch','terminal'))""",
                (slot,),
            )
            return (
                db.execute(
                    "INSERT OR IGNORE INTO claimed VALUES (?,?)", (slot, submission)
                ).rowcount
                == 1
            )

    def add(self, submission: str, phase: str, **data: Any) -> None:
        with self.connection() as db:
            try:
                db.execute(
                    "INSERT INTO event(submission,phase,stamp,data) VALUES(?,?,?,?)",
                    (submission, phase, utc(), compact(data).decode()),
                )
            except sqlite3.IntegrityError:
                raise StudyError("duplicate_slot") from None

    def events(self) -> list[dict[str, Any]]:
        return self.read_events(self.path)

    @staticmethod
    def read_events(path: Path) -> list[dict[str, Any]]:
        with closing(
            sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=15)
        ) as db:
            return [
                dict(seq=s, submission=i, phase=p, utc=t, **json.loads(d))
                for s, i, p, t, d in db.execute("SELECT * FROM event ORDER BY seq")
            ]

    def private(self, submission: str, kind: str, data: bytes) -> str:
        # Use a digest for the filename even if an external submission id contains separators.
        if self.private_directory is None or kind not in ("context", "response"):
            raise StudyError("private_directory_required")
        path = self.private_directory / (digest(submission.encode()) + "." + kind)
        write_once(path, data)
        return digest(data)
