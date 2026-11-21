"""JSON report persistence."""

import json
from pathlib import Path

from arena.core.bounded_io import read_bytes_bounded
from arena.core.errors import StorageError
from arena.core.limits import RUN_DOCUMENT_BYTES
from arena.core.models import RunResult


def write_json_report(run: RunResult, output: Path) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    document = (json.dumps(run.model_dump(mode="json"), indent=2) + "\n").encode("utf-8")
    if len(document) > RUN_DOCUMENT_BYTES:
        raise StorageError("run report exceeds the storage byte limit")
    output.write_bytes(document)


def read_json_report(path: Path) -> RunResult:
    return RunResult.model_validate_json(
        read_bytes_bounded(path, RUN_DOCUMENT_BYTES, label="run report")
    )
