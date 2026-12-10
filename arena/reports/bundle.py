"""Recursive, content-addressed evidence bundles for saved benchmark runs."""

from __future__ import annotations

import hashlib
import json
import os
import stat
import tempfile
from dataclasses import dataclass, field, replace
from pathlib import Path, PurePosixPath
from typing import Any

from arena.benchmark.snapshot import SnapshotLimits, snapshot_pack
from arena.core import limits
from arena.core.errors import ArenaError
from arena.core.limits import RUN_DOCUMENT_BYTES

CHECKSUMS_FILENAME = "checksums.json"
CHECKSUM_SCHEMA = "arena.checksums/4"
RUN_ATTESTATION_RELATIVE_PATH = "attestation/runner-attestation.json"
_EXCLUDED_PATHS = {CHECKSUMS_FILENAME, RUN_ATTESTATION_RELATIVE_PATH}
MAX_BUNDLE_ARTIFACTS = limits.SNAPSHOT_MAX_FILES
MAX_BUNDLE_BYTES = limits.SNAPSHOT_MAX_TOTAL_BYTES
MAX_BUNDLE_DEPTH = limits.SNAPSHOT_MAX_DEPTH
MAX_BUNDLE_DIRECTORIES = limits.SNAPSHOT_MAX_DIRS
MAX_BUNDLE_ENTRIES = limits.SNAPSHOT_MAX_ENTRIES
_BUNDLE_SNAPSHOT_LIMITS = SnapshotLimits(
    max_file_bytes=MAX_BUNDLE_BYTES,
    max_total_bytes=MAX_BUNDLE_BYTES,
    max_files=MAX_BUNDLE_ARTIFACTS,
    max_directories=MAX_BUNDLE_DIRECTORIES,
    max_entries=MAX_BUNDLE_ENTRIES,
    max_depth=MAX_BUNDLE_DEPTH,
    max_manifest_entries=MAX_BUNDLE_ENTRIES,
)


class BundleError(ValueError):
    pass


def _read_regular_file(path: Path, max_bytes: int) -> bytes:
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    descriptor = os.open(path, flags)
    try:
        before = os.fstat(descriptor)
        if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
            raise BundleError(f"not a standalone regular file: {path}")
        if before.st_size > max_bytes:
            raise BundleError(f"checksum document is too large: {path}")
        chunks: list[bytes] = []
        total = 0
        while True:
            chunk = os.read(descriptor, min(65536, max_bytes - total + 1))
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                raise BundleError(f"checksum document is too large: {path}")
            chunks.append(chunk)
        after = os.fstat(descriptor)
        before_identity = (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns)
        after_identity = (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns)
        if before_identity != after_identity or total != before.st_size:
            raise BundleError(f"checksum document changed while reading: {path}")
        return b"".join(chunks)
    finally:
        os.close(descriptor)


def _validate_recorded_name(name: str) -> None:
    path = PurePosixPath(name)
    if (
        not name
        or "\x00" in name
        or "\\" in name
        or path.is_absolute()
        or any(part in {"", ".", ".."} for part in path.parts)
        or len(name) > 1024
    ):
        raise BundleError(f"invalid recorded artifact path: {name!r}")


def _sha256(path: Path) -> str:
    flags = os.O_RDONLY
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    descriptor = os.open(path, flags)
    try:
        before = os.fstat(descriptor)
        if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
            raise BundleError(f"artifact is not a standalone regular file: {path}")
        digest = hashlib.sha256()
        with os.fdopen(descriptor, "rb", closefd=False) as handle:
            for chunk in iter(lambda: handle.read(65536), b""):
                digest.update(chunk)
        after = os.fstat(descriptor)
        identity_before = (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns)
        identity_after = (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns)
        if identity_before != identity_after:
            raise BundleError(f"artifact changed while hashing: {path}")
        return digest.hexdigest()
    finally:
        os.close(descriptor)


def _validate_standalone_file(path: Path, label: str) -> None:
    try:
        metadata = path.lstat()
    except FileNotFoundError:
        return
    if stat.S_ISLNK(metadata.st_mode):
        raise BundleError(f"symlink artifact is not allowed: {label}")
    if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
        raise BundleError(f"artifact is not a standalone regular file: {label}")


def _snapshot_inventory(
    snapshot_root: Path,
    metadata_root: Path | None = None,
) -> tuple[dict[str, str], dict[str, object], int, int]:
    hashes: dict[str, str] = {}
    modes: dict[str, int] = {}
    directories: list[dict[str, object]] = []
    total_bytes = 0
    metadata_root = metadata_root or snapshot_root
    try:
        root_mode = stat.S_IMODE(metadata_root.stat().st_mode)
    except OSError as exc:
        raise BundleError(f"cannot stat evidence bundle root: {exc}") from exc
    stack = [snapshot_root]
    while stack:
        directory = stack.pop()
        depth = len(directory.relative_to(snapshot_root).parts)
        if depth > MAX_BUNDLE_DEPTH:
            raise BundleError("evidence bundle exceeds the maximum directory depth")
        try:
            entries = sorted(os.scandir(directory), key=lambda entry: entry.name)
        except OSError as exc:
            raise BundleError(f"cannot scan evidence bundle: {exc}") from exc
        for entry in entries:
            relative = Path(entry.path).relative_to(snapshot_root).as_posix()
            if entry.is_symlink():
                raise BundleError(f"symlink artifact is not allowed: {relative}")
            if entry.is_dir(follow_symlinks=False):
                source_entry = metadata_root / relative
                metadata = source_entry.lstat()
                if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISDIR(metadata.st_mode):
                    raise BundleError(f"source directory changed: {relative}")
                directories.append({"path": relative, "mode": stat.S_IMODE(metadata.st_mode)})
                if len(directories) > MAX_BUNDLE_DIRECTORIES:
                    raise BundleError("evidence bundle contains too many directories")
                stack.append(Path(entry.path))
                continue
            if relative in _EXCLUDED_PATHS:
                continue
            if not entry.is_file(follow_symlinks=False):
                raise BundleError(f"special artifact is not allowed: {relative}")
            metadata = entry.stat(follow_symlinks=False)
            source_metadata = (metadata_root / relative).lstat()
            if metadata.st_nlink != 1 or source_metadata.st_nlink != 1:
                raise BundleError(f"hard-linked artifact is not allowed: {relative}")
            if stat.S_ISLNK(source_metadata.st_mode) or not stat.S_ISREG(source_metadata.st_mode):
                raise BundleError(f"source file changed: {relative}")
            hashes[relative] = _sha256(Path(entry.path))
            modes[relative] = stat.S_IMODE(source_metadata.st_mode)
            total_bytes += metadata.st_size
            if len(hashes) > MAX_BUNDLE_ARTIFACTS:
                raise BundleError("evidence bundle contains too many artifacts")
            if total_bytes > MAX_BUNDLE_BYTES:
                raise BundleError("evidence bundle exceeds the maximum total size")
    inventory: dict[str, object] = {
        "root_mode": root_mode,
        "modes": dict(sorted(modes.items())),
        "directories": sorted(directories, key=lambda item: str(item["path"])),
    }
    return dict(sorted(hashes.items())), inventory, len(hashes), total_bytes


def _recursive_inventory(
    run_dir: Path,
) -> tuple[dict[str, str], dict[str, object], int, int]:
    try:
        with snapshot_pack(
            run_dir,
            snapshot_limits=_BUNDLE_SNAPSHOT_LIMITS,
            verify_source_on_exit=True,
        ) as snapshot:
            return _snapshot_inventory(snapshot.root, snapshot.source)
    except ArenaError as exc:
        raise BundleError(str(exc)) from exc


def bundle_id(file_hashes: dict[str, str], inventory: dict[str, object] | None = None) -> str:
    document: dict[str, object] = {"files": file_hashes}
    if inventory is not None:
        document["inventory"] = inventory
    canonical = json.dumps(
        document,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _legacy_bundle_id(file_hashes: dict[str, str]) -> str:
    canonical = json.dumps(file_hashes, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def write_bundle_checksums(run_dir: Path) -> str:
    hashes, inventory, entry_count, total_bytes = _recursive_inventory(run_dir)
    identifier = bundle_id(hashes, inventory)
    payload = {
        "schema": CHECKSUM_SCHEMA,
        "hash_algorithm": "sha256",
        "bundle_id": identifier,
        "entry_count": entry_count,
        "total_bytes": total_bytes,
        "files": hashes,
        "inventory": inventory,
    }
    destination = run_dir / CHECKSUMS_FILENAME
    descriptor, temporary_name = tempfile.mkstemp(prefix=".checksums-", dir=run_dir)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary, 0o600)
        os.replace(temporary, destination)
        directory_descriptor = os.open(run_dir, os.O_RDONLY)
        try:
            os.fsync(directory_descriptor)
        finally:
            os.close(directory_descriptor)
    finally:
        temporary.unlink(missing_ok=True)
    return identifier


@dataclass
class BundleVerification:
    ok: bool
    bundle_id: str | None = None
    bundle_id_ok: bool = True
    missing: list[str] = field(default_factory=list)
    modified: list[str] = field(default_factory=list)
    metadata_modified: list[str] = field(default_factory=list)
    added: list[str] = field(default_factory=list)
    expected_id_ok: bool = True
    error: str | None = None
    schema: str | None = None
    artifact_count: int | None = None
    total_bytes: int | None = None
    inventory_metadata_ok: bool = True


def verify_bundle(run_dir: Path, *, expected_id: str | None = None) -> BundleVerification:
    checksums = run_dir / CHECKSUMS_FILENAME
    try:
        _validate_standalone_file(checksums, CHECKSUMS_FILENAME)
    except BundleError as exc:
        return BundleVerification(ok=False, error=str(exc))
    if not checksums.is_file():
        return BundleVerification(ok=False, error="no checksums.json")
    try:
        with snapshot_pack(
            run_dir,
            snapshot_limits=_BUNDLE_SNAPSHOT_LIMITS,
            verify_source_on_exit=True,
        ) as snapshot:
            return _verify_bundle_snapshot(
                snapshot.root, expected_id=expected_id, metadata_root=snapshot.source
            )
    except (ArenaError, OSError, json.JSONDecodeError, KeyError, TypeError, BundleError) as exc:
        return BundleVerification(ok=False, error=f"unreadable evidence bundle: {exc}")


def read_verified_run_json(
    run_dir: Path,
    *,
    max_total_bytes: int = MAX_BUNDLE_BYTES,
) -> tuple[bytes | None, BundleVerification]:
    checksums = run_dir / CHECKSUMS_FILENAME
    try:
        _validate_standalone_file(checksums, CHECKSUMS_FILENAME)
    except BundleError as exc:
        return None, BundleVerification(ok=False, error=str(exc))
    if not checksums.is_file():
        return None, BundleVerification(ok=False, error="no checksums.json")
    bounded_total = min(MAX_BUNDLE_BYTES, max_total_bytes)
    if bounded_total <= 0:
        return None, BundleVerification(ok=False, error="bundle verification work budget exhausted")
    snapshot_limits = replace(
        _BUNDLE_SNAPSHOT_LIMITS,
        max_file_bytes=bounded_total,
        max_total_bytes=bounded_total,
    )
    try:
        with snapshot_pack(
            run_dir,
            snapshot_limits=snapshot_limits,
            verify_source_on_exit=True,
        ) as snapshot:
            current, current_inventory, artifact_count, total_bytes = _snapshot_inventory(
                snapshot.root, snapshot.source
            )
            try:
                verification = _verify_bundle_snapshot(
                    snapshot.root,
                    expected_id=None,
                    current=current,
                    current_inventory=current_inventory,
                    metadata_root=snapshot.source,
                    artifact_count=artifact_count,
                    total_bytes=total_bytes,
                )
            except (OSError, json.JSONDecodeError, KeyError, TypeError, BundleError) as exc:
                return None, BundleVerification(
                    ok=False,
                    error=f"unreadable evidence bundle: {exc}",
                    artifact_count=artifact_count,
                    total_bytes=total_bytes,
                )
            if not verification.ok:
                return None, verification
            try:
                document = _read_regular_file(snapshot.root / "run.json", RUN_DOCUMENT_BYTES)
            except BundleError as exc:
                return None, BundleVerification(
                    ok=False,
                    error=str(exc),
                    artifact_count=artifact_count,
                    total_bytes=total_bytes,
                )
            return document, verification
    except (ArenaError, OSError, json.JSONDecodeError, KeyError, TypeError, BundleError) as exc:
        return None, BundleVerification(ok=False, error=f"unreadable evidence bundle: {exc}")


def _validated_inventory(value: Any) -> dict[str, object]:
    if not isinstance(value, dict):
        raise TypeError("invalid bundle inventory")
    root_mode = value.get("root_mode")
    modes = value.get("modes")
    directories = value.get("directories")
    if (
        not isinstance(root_mode, int)
        or isinstance(root_mode, bool)
        or not isinstance(modes, dict)
        or not isinstance(directories, list)
    ):
        raise TypeError("invalid bundle inventory")
    normalized_modes: dict[str, int] = {}
    for path, mode in modes.items():
        if not isinstance(path, str) or not isinstance(mode, int) or isinstance(mode, bool):
            raise TypeError("invalid bundle file mode")
        _validate_recorded_name(path)
        normalized_modes[path] = mode
    normalized_directories: list[dict[str, object]] = []
    for item in directories:
        if not isinstance(item, dict):
            raise TypeError("invalid bundle directory entry")
        path = item.get("path")
        mode = item.get("mode")
        if not isinstance(path, str) or not isinstance(mode, int) or isinstance(mode, bool):
            raise TypeError("invalid bundle directory entry")
        _validate_recorded_name(path)
        normalized_directories.append({"path": path, "mode": mode})
    return {
        "root_mode": root_mode,
        "modes": dict(sorted(normalized_modes.items())),
        "directories": sorted(normalized_directories, key=lambda item: str(item["path"])),
    }


def _without_reserved_attestation_directory(inventory: dict[str, object]) -> dict[str, object]:
    directories = inventory.get("directories")
    if not isinstance(directories, list):
        return inventory
    return {
        **inventory,
        "directories": [
            item
            for item in directories
            if not (isinstance(item, dict) and item.get("path") == "attestation")
        ],
    }


def _inventory_diff(recorded: dict[str, object], current: dict[str, object]) -> list[str]:
    changed: set[str] = set()
    if recorded.get("root_mode") != current.get("root_mode"):
        changed.add("<root>")
    recorded_modes = recorded.get("modes")
    current_modes = current.get("modes")
    if isinstance(recorded_modes, dict) and isinstance(current_modes, dict):
        changed.update(
            path
            for path in set(recorded_modes) | set(current_modes)
            if recorded_modes.get(path) != current_modes.get(path)
        )
    recorded_dirs = recorded.get("directories")
    current_dirs = current.get("directories")
    if isinstance(recorded_dirs, list) and isinstance(current_dirs, list):
        recorded_map = {str(item.get("path")): item.get("mode") for item in recorded_dirs}
        current_map = {str(item.get("path")): item.get("mode") for item in current_dirs}
        changed.update(
            path
            for path in set(recorded_map) | set(current_map)
            if recorded_map.get(path) != current_map.get(path)
        )
    return sorted(changed)


def _verify_bundle_snapshot(
    snapshot_root: Path,
    *,
    expected_id: str | None,
    metadata_root: Path | None = None,
    current: dict[str, str] | None = None,
    current_inventory: dict[str, object] | None = None,
    artifact_count: int | None = None,
    total_bytes: int | None = None,
) -> BundleVerification:
    checksums = snapshot_root / CHECKSUMS_FILENAME
    _validate_standalone_file(checksums, CHECKSUMS_FILENAME)
    if (
        current is None
        or current_inventory is None
        or artifact_count is None
        or total_bytes is None
    ):
        current, current_inventory, artifact_count, total_bytes = _snapshot_inventory(
            snapshot_root, metadata_root
        )
    recorded_document = json.loads(_read_regular_file(checksums, 32 * 1024 * 1024))
    if not isinstance(recorded_document, dict):
        raise TypeError("checksums document is not an object")
    recorded_files = recorded_document["files"]
    recorded_id = recorded_document.get("bundle_id")
    if not isinstance(recorded_files, dict) or len(recorded_files) > MAX_BUNDLE_ARTIFACTS:
        raise TypeError("invalid checksums file map")
    if not all(
        isinstance(name, str) and isinstance(value, str) and len(value) == 64
        for name, value in recorded_files.items()
    ):
        raise TypeError("invalid checksums file map")
    for name in recorded_files:
        _validate_recorded_name(name)
    schema = recorded_document.get("schema")
    metadata_modified: list[str] = []
    inventory_metadata_ok = True
    if schema == CHECKSUM_SCHEMA:
        if recorded_document.get("hash_algorithm") != "sha256":
            raise TypeError("unsupported checksum hash algorithm")
        recorded_inventory = _validated_inventory(recorded_document.get("inventory"))
        recorded_count = recorded_document.get("entry_count")
        recorded_bytes = recorded_document.get("total_bytes")
        if (
            not isinstance(recorded_count, int)
            or isinstance(recorded_count, bool)
            or not isinstance(recorded_bytes, int)
            or isinstance(recorded_bytes, bool)
        ):
            raise TypeError("invalid recursive checksum metadata")
        metadata_modified = _inventory_diff(
            _without_reserved_attestation_directory(recorded_inventory),
            _without_reserved_attestation_directory(current_inventory),
        )
        inventory_metadata_ok = (
            recorded_count == artifact_count
            and recorded_bytes == total_bytes
            and not metadata_modified
        )
        expected_bundle_id = bundle_id(recorded_files, recorded_inventory)
    elif schema in {None, "arena.checksums/3"}:
        expected_bundle_id = _legacy_bundle_id(recorded_files)
    else:
        return BundleVerification(
            ok=False,
            error=f"unsupported checksum schema: {schema}",
            artifact_count=artifact_count,
            total_bytes=total_bytes,
        )
    missing = sorted(set(recorded_files) - set(current))
    added = sorted(set(current) - set(recorded_files))
    modified = sorted(
        name for name in set(recorded_files) & set(current) if recorded_files[name] != current[name]
    )
    bundle_id_ok = recorded_id == expected_bundle_id
    expected_id_ok = expected_id is None or recorded_id == expected_id
    ok = (
        not missing
        and not added
        and not modified
        and bundle_id_ok
        and expected_id_ok
        and inventory_metadata_ok
    )
    return BundleVerification(
        ok=ok,
        bundle_id=recorded_id,
        bundle_id_ok=bundle_id_ok,
        missing=missing,
        modified=modified,
        metadata_modified=metadata_modified,
        added=added,
        expected_id_ok=expected_id_ok,
        schema=schema,
        artifact_count=artifact_count,
        total_bytes=total_bytes,
        inventory_metadata_ok=inventory_metadata_ok,
    )
