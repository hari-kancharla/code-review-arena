from __future__ import annotations

import os
import stat
from dataclasses import dataclass
from pathlib import Path

from arena.attestation.service import run_document_sha256
from arena.core.errors import StorageError
from arena.core.models import RunResult
from arena.reports.bundle import CHECKSUMS_FILENAME, read_verified_run_json
from arena.storage.repository import RunRepository

DEFAULT_RECONCILE_MAX_RUNS = 100
DEFAULT_RECONCILE_MAX_BYTES = 1024 * 1024 * 1024


@dataclass(frozen=True)
class ReconciliationReport:
    file_run_ids: set[str]
    database_run_ids: set[str]
    invalid_file_run_ids: set[str]
    invalid_bundle_run_ids: set[str]
    content_conflict_run_ids: set[str]
    file_scan_complete: bool = True
    database_scan_complete: bool = True
    work_exhausted: bool = False
    scanned_file_count: int = 0

    @property
    def file_only(self) -> set[str]:
        return self.file_run_ids - self.database_run_ids

    @property
    def database_only(self) -> set[str]:
        return self.database_run_ids - self.file_run_ids

    @property
    def reconciled(self) -> bool:
        return (
            self.file_scan_complete
            and self.database_scan_complete
            and not self.work_exhausted
            and not (
                self.file_only
                or self.database_only
                or self.invalid_file_run_ids
                or self.invalid_bundle_run_ids
                or self.content_conflict_run_ids
            )
        )

    def model_dump(self) -> dict[str, object]:
        return {
            "reconciled": self.reconciled,
            "file_run_count": len(self.file_run_ids),
            "scanned_file_count": self.scanned_file_count,
            "database_run_count": len(self.database_run_ids),
            "file_scan_complete": self.file_scan_complete,
            "database_scan_complete": self.database_scan_complete,
            "work_exhausted": self.work_exhausted,
            "file_only": sorted(self.file_only),
            "database_only": sorted(self.database_only),
            "content_conflicts": sorted(self.content_conflict_run_ids),
            "invalid_file_runs": sorted(self.invalid_file_run_ids),
            "invalid_bundles": sorted(self.invalid_bundle_run_ids),
        }


@dataclass(frozen=True)
class _FileScan:
    runs: dict[str, RunResult]
    invalid_files: set[str]
    invalid_bundles: set[str]
    complete: bool
    work_exhausted: bool

    @property
    def file_ids(self) -> set[str]:
        return set(self.runs) | self.invalid_files | self.invalid_bundles


def _candidate_run_dirs(runs_dir: Path, *, max_runs: int) -> tuple[list[Path], bool]:
    if not runs_dir.is_dir() or runs_dir.is_symlink():
        return [], False
    candidates: list[Path] = []
    scanned_entries = 0
    max_entries = max_runs * 4 + 16
    try:
        with os.scandir(runs_dir) as entries:
            for entry in entries:
                scanned_entries += 1
                if scanned_entries > max_entries or len(candidates) >= max_runs:
                    return candidates, False
                try:
                    metadata = entry.stat(follow_symlinks=False)
                except OSError:
                    return candidates, False
                if stat.S_ISDIR(metadata.st_mode):
                    candidates.append(Path(entry.path))
    except OSError:
        return [], False
    return candidates, True


def _metadata_bytes(run_dir: Path) -> int:
    total = 0
    for relative in (CHECKSUMS_FILENAME, "attestation/runner-attestation.json"):
        try:
            metadata = (run_dir / relative).lstat()
        except OSError:
            continue
        if stat.S_ISREG(metadata.st_mode):
            total += metadata.st_size
    return total


def _load_file_runs(
    runs_dir: Path,
    *,
    max_runs: int,
    max_total_bytes: int,
) -> _FileScan:
    if max_runs < 1 or max_total_bytes < 1:
        raise ValueError("reconciliation work limits must be positive")
    candidates, complete = _candidate_run_dirs(runs_dir, max_runs=max_runs)
    selected = candidates[:max_runs]
    runs: dict[str, RunResult] = {}
    invalid_files: set[str] = set()
    invalid_bundles: set[str] = set()
    remaining = max_total_bytes
    work_exhausted = False
    for run_dir in selected:
        run_id = run_dir.name
        if remaining <= 0:
            work_exhausted = True
            complete = False
            break
        if not (run_dir / CHECKSUMS_FILENAME).is_file():
            invalid_bundles.add(run_id)
            continue
        document, verification = read_verified_run_json(
            run_dir,
            max_total_bytes=remaining,
        )
        if verification.total_bytes is not None:
            spent = verification.total_bytes + _metadata_bytes(run_dir)
        elif verification.ok:
            spent = 0
        else:
            work_exhausted = True
            complete = False
            break
        if spent > remaining:
            work_exhausted = True
            complete = False
            break
        remaining -= spent
        if not verification.ok or document is None:
            invalid_bundles.add(run_id)
            continue
        try:
            run = RunResult.model_validate_json(document)
        except (OSError, ValueError):
            invalid_files.add(run_id)
            continue
        if run.run_id != run_id:
            invalid_files.add(run_id)
            continue
        runs[run_id] = run
    return _FileScan(
        runs=runs,
        invalid_files=invalid_files,
        invalid_bundles=invalid_bundles,
        complete=complete,
        work_exhausted=work_exhausted,
    )


def reconcile_storage(
    runs_dir: Path,
    db_path: Path,
    *,
    max_runs: int = DEFAULT_RECONCILE_MAX_RUNS,
    max_total_bytes: int = DEFAULT_RECONCILE_MAX_BYTES,
) -> ReconciliationReport:
    file_budget = max(1, max_total_bytes // 2)
    database_budget = max(1, max_total_bytes - file_budget)
    file_scan = _load_file_runs(
        runs_dir,
        max_runs=max_runs,
        max_total_bytes=file_budget,
    )
    repository = RunRepository(db_path)
    try:
        database_digests = repository.run_digests(
            limit=max_runs + 1,
            max_bytes=database_budget,
        )
    except StorageError:
        database_digests = {}
        database_scan_complete = False
    else:
        database_scan_complete = len(database_digests) <= max_runs
    if not database_scan_complete:
        database_digests = dict(sorted(database_digests.items())[:max_runs])
    database_ids = set(database_digests)
    file_ids = file_scan.file_ids
    content_conflicts = {
        run_id
        for run_id in set(file_scan.runs) & database_ids
        if run_document_sha256(file_scan.runs[run_id]) != database_digests[run_id]
    }
    return ReconciliationReport(
        file_run_ids=file_ids,
        database_run_ids=database_ids,
        invalid_file_run_ids=file_scan.invalid_files,
        invalid_bundle_run_ids=file_scan.invalid_bundles,
        content_conflict_run_ids=content_conflicts,
        file_scan_complete=file_scan.complete,
        database_scan_complete=database_scan_complete,
        work_exhausted=file_scan.work_exhausted or not database_scan_complete,
        scanned_file_count=len(file_ids),
    )


def import_file_runs(
    runs_dir: Path,
    db_path: Path,
    *,
    max_runs: int = DEFAULT_RECONCILE_MAX_RUNS,
    max_total_bytes: int = DEFAULT_RECONCILE_MAX_BYTES,
) -> list[str]:
    if max_runs < 1 or max_total_bytes < 1:
        raise ValueError("storage import work limits must be positive")
    candidates, complete = _candidate_run_dirs(runs_dir, max_runs=max_runs)
    if not complete or len(candidates) > max_runs:
        raise StorageError("storage import exceeds its run-count safety limit")
    repository = RunRepository(db_path)
    existing = repository.list_run_ids(limit=max_runs + 1)
    new_run_count = sum(candidate.name not in existing for candidate in candidates)
    if len(existing) + new_run_count > max_runs:
        raise StorageError("storage import exceeds its run-count safety limit")
    admitted: list[tuple[str, RunResult]] = []
    remaining = max_total_bytes
    for run_dir in candidates:
        run_id = run_dir.name
        if run_id in existing:
            continue
        if remaining <= 0:
            raise StorageError("storage import exceeds its verification byte budget")
        if not (run_dir / CHECKSUMS_FILENAME).is_file():
            continue
        document, verification = read_verified_run_json(
            run_dir,
            max_total_bytes=remaining,
        )
        if verification.total_bytes is not None:
            spent = verification.total_bytes + _metadata_bytes(run_dir)
        elif verification.ok:
            spent = 0
        else:
            raise StorageError("storage import could not bound bundle verification work")
        if spent > remaining:
            raise StorageError("storage import exceeds its verification byte budget")
        remaining -= spent
        if not verification.ok or document is None:
            continue
        try:
            run = RunResult.model_validate_json(document)
        except (OSError, ValueError):
            continue
        if run.run_id == run_id:
            admitted.append((run_id, run))
    reserved = repository.reserve_imports(
        [run_id for run_id, _ in admitted],
        max_runs=max_runs,
    )
    imported: list[str] = []
    try:
        reserved_set = set(reserved)
        for run_id, run in admitted:
            if run_id in reserved_set:
                repository.import_run(run)
                imported.append(run_id)
    finally:
        repository.release_imports(reserved)
    return sorted(imported)
