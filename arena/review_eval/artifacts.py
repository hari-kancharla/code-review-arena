"""Bounded, strict, content-bound local review artifacts."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from pathlib import Path
from typing import Any

from arena.core import limits
from arena.reviewers.strict_json import strict_loads


def digest(value: object) -> str:
    encoded = json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def read_document(path: Path) -> dict[str, Any]:
    with path.open("rb") as stream:
        raw = stream.read(limits.REVIEW_DATASET_BYTES + 1)
    if len(raw) > limits.REVIEW_DATASET_BYTES:
        raise ValueError("review artifact exceeds the byte limit")
    document = strict_loads(raw.decode("utf-8"))
    if not isinstance(document, dict):
        raise ValueError("review artifact must be an object")
    return document


def write_document(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    body = json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n"
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, prefix=".artifact-", delete=False
        ) as stream:
            temporary = Path(stream.name)
            stream.write(body)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
