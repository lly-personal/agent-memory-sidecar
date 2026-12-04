from __future__ import annotations

import errno
import hashlib
import json
import os
import shutil
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Sequence

from .errors import CoreError
from .file_security import (
    assert_physical_regular_file,
    logical_absolute,
    prepare_store_parent,
    read_physical_regular_bytes,
)
from .instructions import (
    FilePlan,
    InstructionRepository,
    assert_physical_directory,
    atomic_write,
    restore_file,
)


@dataclass(frozen=True)
class PlannedWrite:
    path: Path
    existed: bool
    before: bytes
    after: bytes

    @classmethod
    def from_file_plan(cls, plan: FilePlan) -> "PlannedWrite":
        return cls(
            path=logical_absolute(plan.path),
            existed=plan.existed,
            before=plan.before,
            after=plan.after,
        )


class FileTransactionCoordinator:
    def __init__(
        self,
        *,
        journal_root: Path,
        repository: InstructionRepository,
        atomic_writer: Callable[[Path, bytes], None] | None = None,
        rmtree: Callable[..., None] | None = None,
    ) -> None:
        self.journal_root = logical_absolute(journal_root)
        self.repository = repository
        self._atomic_write = atomic_writer or atomic_write
        self._rmtree = rmtree or shutil.rmtree

    def recover(self) -> list[str]:
        assert_physical_directory(self.journal_root, allow_missing=True)
        try:
            directories = sorted(self.journal_root.iterdir())
        except FileNotFoundError:
            return []
        recovered: list[str] = []
        for directory in directories:
            if not directory.is_dir():
                continue
            manifest_path = directory / "manifest.json"
            try:
                assert_physical_directory(directory, allow_missing=True)
                if directory.name.startswith(".cleanup-tx_"):
                    self._delete_retired_journal(directory)
                    recovered.append(directory.name.removeprefix(".cleanup-"))
                    continue
                if directory.name.startswith(".staging-tx_"):
                    import time

                    try:
                        age = time.time() - directory.stat().st_mtime
                    except OSError:
                        continue
                    if age > 300:
                        self._rmtree(directory, ignore_errors=True)
                    continue
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                transaction_id = str(manifest["transaction_id"])
                files = list(manifest["files"])
                if (
                    manifest.get("contract_version") != "instruction_transaction_v3"
                    or directory.name != transaction_id
                    or manifest.get("state") not in {"prepared", "committed"}
                    or not files
                ):
                    raise CoreError(
                        "instruction_recovery_invalid",
                        "instruction transaction journal is malformed",
                        journal=str(directory),
                    )
                paths = self._validate_journal_files(directory=directory, files=files, verify_snapshots=False)
                with self.repository.lock_paths(paths):
                    if not directory.exists():
                        continue
                    fresh = json.loads(manifest_path.read_text(encoding="utf-8"))
                    if (
                        {k: v for k, v in fresh.items() if k != "state"}
                        != {k: v for k, v in manifest.items() if k != "state"}
                        or fresh.get("state") not in {"prepared", "committed"}
                    ):
                        raise CoreError("instruction_recovery_invalid", "journal identity changed while acquiring locks")
                    self._validate_journal_files(directory=directory, files=files)
                    committed = fresh["state"] == "committed"
                    for index, (item, path) in enumerate(zip(files, paths)):
                        before = (directory / f"{index}.before").read_bytes()
                        after = (directory / f"{index}.after").read_bytes()
                        existed, actual_bytes = read_physical_regular_bytes(
                            path,
                            allow_missing_parent=True,
                            unsafe_code="instruction_target_unsafe",
                        )
                        actual_state = (existed, actual_bytes)
                        valid_states = {
                            (bool(item["before_existed"]), before),
                            (bool(item["after_existed"]), after),
                        }
                        if actual_state not in valid_states:
                            raise CoreError(
                                "instruction_recovery_drift",
                                "instruction target changed outside the incomplete transaction",
                                path=str(path),
                            )
                        restore_file(
                            path=path,
                            existed=bool(item["after_existed"]) if committed else bool(item["before_existed"]),
                            data=after if committed else before,
                        )
                    self._discard_journal(directory)
                    recovered.append(transaction_id)
            except CoreError:
                raise
            except FileNotFoundError as exc:
                if not directory.exists():
                    continue
                raise CoreError(
                    "instruction_recovery_failed",
                    "an incomplete instruction transaction could not be read",
                    journal=str(directory),
                ) from exc
            except Exception as exc:
                raise CoreError(
                    "instruction_recovery_failed",
                    "an incomplete instruction transaction could not be recovered",
                    journal=str(directory),
                ) from exc
        self._remove_empty_journal_root()
        return recovered

    def apply_writes(
        self,
        *,
        writes: Sequence[PlannedWrite],
        extra_lock_paths: Sequence[Path] = (),
        under_lock_check: Callable[[], None] | None = None,
        already_locked: bool = False,
    ) -> str:
        if not already_locked:
            self.recover()
        transaction_id = f"tx_{uuid.uuid4().hex}"
        lock_targets = [*extra_lock_paths, *(w.path for w in writes)]
        committed = False
        import contextlib

        lock_ctx = contextlib.nullcontext() if already_locked else self.repository.lock_paths(lock_targets)
        try:
            with lock_ctx:
                if under_lock_check is not None:
                    under_lock_check()
                self._assert_unchanged(writes)
                journal = self._write_journal(transaction_id=transaction_id, writes=writes)
                written: list[PlannedWrite] = []
                try:
                    for item in writes:
                        prepare_store_parent(item.path)
                        if not item.existed or item.after != item.before:
                            written.append(item)
                            self._atomic_write(item.path, item.after)
                        existed, actual = read_physical_regular_bytes(
                            item.path,
                            allow_missing_parent=False,
                            unsafe_code="instruction_target_unsafe",
                        )
                        if not existed or actual != item.after:
                            raise CoreError(
                                "instruction_write_verification_failed",
                                "instruction target did not match planned bytes",
                                path=str(item.path),
                            )
                    self._set_journal_state(journal, "committed")
                    committed = True
                    self._discard_journal(journal)
                    self._remove_empty_journal_root()
                    return transaction_id
                except BaseException:
                    if not committed:
                        preserved_concurrent = False
                        for item in reversed(written):
                            existed, cur_bytes = read_physical_regular_bytes(
                                item.path,
                                allow_missing_parent=True,
                                unsafe_code="instruction_target_unsafe",
                            )
                            if existed == item.existed and cur_bytes == item.before:
                                continue
                            if existed and cur_bytes == item.after:
                                restore_file(path=item.path, existed=item.existed, data=item.before)
                            else:
                                preserved_concurrent = True
                        if not preserved_concurrent:
                            self._discard_journal(journal, ignore_errors=True)
                            self._remove_empty_journal_root()
                    raise
        except BaseException as exc:
            if committed:
                raise CoreError(
                    "instruction_cleanup_required",
                    "instruction operation committed; transaction cleanup is incomplete",
                    operation_committed=True,
                    recovery_required=True,
                    transaction_id=transaction_id,
                ) from exc
            raise

    def _assert_unchanged(self, writes: Sequence[PlannedWrite]) -> None:
        for item in writes:
            existed, actual = read_physical_regular_bytes(
                item.path,
                allow_missing_parent=True,
                unsafe_code="instruction_target_unsafe",
            )
            if existed != item.existed or actual != item.before:
                raise CoreError(
                    "instruction_drift",
                    "instruction target changed after planning",
                    path=str(item.path),
                )

    def _validate_journal_files(
        self,
        *,
        directory: Path,
        files: list[Any],
        verify_snapshots: bool = True,
    ) -> list[Path]:
        paths: list[Path] = []
        seen: set[str] = set()
        for index, item in enumerate(files):
            if not isinstance(item, dict):
                raise CoreError(
                    "instruction_recovery_invalid",
                    "instruction transaction file entry is malformed",
                    journal=str(directory),
                )
            path = Path(str(item.get("path") or ""))
            key = str(path.resolve(strict=False)).casefold()
            if not path.is_absolute() or key in seen:
                raise CoreError(
                    "instruction_recovery_invalid",
                    "instruction transaction target is invalid",
                    journal=str(directory),
                )
            assert_physical_regular_file(
                path,
                allow_missing=True,
                allow_missing_parent=True,
                unsafe_code="instruction_target_unsafe",
            )
            before = directory / f"{index}.before"
            after = directory / f"{index}.after"
            if verify_snapshots and (
                not before.is_file()
                or not after.is_file()
                or _sha256(before.read_bytes()) != str(item.get("before_sha256") or "")
                or _sha256(after.read_bytes()) != str(item.get("after_sha256") or "")
            ):
                raise CoreError(
                    "instruction_recovery_invalid",
                    "instruction transaction snapshots failed checksum validation",
                    journal=str(directory),
                )
            seen.add(key)
            paths.append(path)
        return paths

    def _write_journal(self, *, transaction_id: str, writes: Sequence[PlannedWrite]) -> Path:
        assert_physical_directory(self.journal_root.parent, allow_missing=True)
        self.journal_root.mkdir(parents=True, exist_ok=True)
        assert_physical_directory(self.journal_root)
        directory = self.journal_root / transaction_id
        staging = self.journal_root / f".staging-{transaction_id}"
        staging.mkdir(exist_ok=False)
        assert_physical_directory(staging)
        files: list[dict[str, object]] = []
        try:
            for index, item in enumerate(writes):
                before = staging / f"{index}.before"
                after = staging / f"{index}.after"
                _durable_write(before, item.before)
                _durable_write(after, item.after)
                files.append(
                    {
                        "path": str(item.path),
                        "before_existed": item.existed,
                        "after_existed": True,
                        "before_sha256": _sha256(item.before),
                        "after_sha256": _sha256(item.after),
                    }
                )
            manifest = {
                "contract_version": "instruction_transaction_v3",
                "transaction_id": transaction_id,
                "state": "prepared",
                "files": files,
            }
            _durable_write(
                staging / "manifest.json",
                json.dumps(manifest, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8"),
            )
            os.replace(staging, directory)
            return directory
        except BaseException:
            self._rmtree(staging, ignore_errors=True)
            raise

    def _set_journal_state(self, directory: Path, state: str) -> None:
        manifest_path = directory / "manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["state"] = state
        _durable_write(
            manifest_path,
            json.dumps(manifest, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8"),
        )

    def _discard_journal(self, directory: Path, *, ignore_errors: bool = False) -> None:
        cleanup = directory.with_name(f".cleanup-{directory.name}")
        try:
            assert_physical_directory(directory, allow_missing=True)
            directory.rename(cleanup)
            self._delete_retired_journal(cleanup, ignore_errors=ignore_errors)
        except FileNotFoundError:
            if not ignore_errors and (directory.exists() or cleanup.exists()):
                raise
        except OSError:
            if not ignore_errors:
                raise

    def _delete_retired_journal(self, directory: Path, *, ignore_errors: bool = False) -> None:
        assert_physical_directory(directory, allow_missing=True)

        def onerror(function, path, exc_info):
            error = exc_info[1]
            if not (isinstance(error, FileNotFoundError) and Path(path) != directory):
                raise error

        self._rmtree(directory, ignore_errors=ignore_errors, onerror=onerror)

    def _remove_empty_journal_root(self) -> None:
        try:
            self.journal_root.rmdir()
        except FileNotFoundError:
            pass
        except OSError as exc:
            if exc.errno not in {errno.ENOTEMPTY, errno.EEXIST}:
                raise


def _durable_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            prefix=f".{path.name}.",
            suffix=".tmp",
            dir=path.parent,
            delete=False,
        ) as handle:
            temporary = Path(handle.name)
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
        temporary = None
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
