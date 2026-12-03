#!/usr/bin/env python3
"""Deterministic project identity and atomic Skill installation for Bootstrap 2.7.0."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import stat
import sys
import tempfile
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from bootstrap_security import (
    is_reparse as _security_is_reparse,
    is_trusted_host_directory_alias as _security_trusted_alias,
    logical_absolute as _security_logical_absolute,
    run_git as _security_run_git,
    validate_physical_directory_chain as _security_validate_chain,
)


BOOTSTRAP_VERSION = "2.7.0"
SCOUT_VERSION = "5.21.0"


class ContractError(ValueError):
    pass


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ContractError(message)


def opaque(prefix: str, value: str) -> str:
    return f"{prefix}_{hashlib.sha256(value.encode('utf-8')).hexdigest()}"


def nonempty(value: Any, path: str, maximum: int = 400) -> None:
    require(isinstance(value, str) and value.strip() != "", f"{path} must be non-empty text")
    require(len(value) <= maximum, f"{path} is too long")


def normalize_remote(raw: str) -> str:
    value = raw.strip()
    require(value != "", "Git remote is empty")
    if re.match(r"^[^/@:\s]+@[^/:\s]+:.+$", value):
        user_host, path = value.split(":", 1)
        host = user_host.split("@", 1)[1].lower()
        normalized = f"{host}/{path.lstrip('/')}"
    else:
        parsed = urlsplit(value)
        if parsed.scheme:
            host = (parsed.hostname or "").lower()
            port = f":{parsed.port}" if parsed.port else ""
            normalized = f"{host}{port}/{parsed.path.lstrip('/')}"
        else:
            normalized = value.replace("\\", "/")
    normalized = normalized.rstrip("/")
    if normalized.lower().endswith(".git"):
        normalized = normalized[:-4]
    return normalized.casefold()


def run_git(path: Path, *args: str) -> str:
    return _security_run_git(
        ["-C", str(path), *args],
        cwd=path,
        error_code=f"git {' '.join(args)} failed",
        error_cls=ContractError,
    )


def inspect_project(path: Path, display_name: str, host_project_ref: str) -> dict[str, Any]:
    nonempty(display_name, "display_name", 120)
    nonempty(host_project_ref, "host_project_ref", 240)
    project_ref = opaque("project", host_project_ref)
    try:
        root = Path(run_git(path, "rev-parse", "--show-toplevel")).resolve()
        relative = path.resolve().relative_to(root).as_posix() or "."
        remote = run_git(path, "remote", "get-url", "origin")
        normalized = normalize_remote(remote)
        identity = opaque("pci", normalized + "\n" + relative.casefold())
        return {
            "project_ref": project_ref,
            "display_name": display_name,
            "identity_kind": "content",
            "content_identity_hash": identity,
            "host_project_ref": host_project_ref,
            "discovered": True,
            "accessible": path.exists(),
            "eligibility": "eligible",
            "eligibility_reason": "Git 工程具备可验证的远端内容身份，可使用隔离 worktree。",
        }
    except (ContractError, ValueError, OSError):
        local_identity = opaque("hostlocal", host_project_ref)
        return {
            "project_ref": project_ref,
            "display_name": display_name,
            "identity_kind": "host_local",
            "content_identity_hash": local_identity,
            "host_project_ref": host_project_ref,
            "discovered": True,
            "accessible": path.exists(),
            "eligibility": "ineligible",
            "eligibility_reason": "缺少可验证的 Git 远端内容身份，仅以本机项目标识记录。",
        }


def _logical_absolute(path: Path) -> Path:
    return _security_logical_absolute(path)


def _is_reparse(value: os.stat_result) -> bool:
    return _security_is_reparse(value)


def _is_trusted_host_directory_alias(
    path: Path,
    value: os.stat_result,
    *,
    platform: str | None = None,
) -> bool:
    return _security_trusted_alias(path, value, platform=platform)


def _assert_directory_chain(path: Path, *, allow_missing_tail: bool) -> None:
    _security_validate_chain(
        path,
        allow_missing_tail=allow_missing_tail,
        error_code="Skill path ancestor is not a physical directory",
        error_cls=ContractError,
    )


def _skill_files(root: Path) -> list[Path]:
    logical = _logical_absolute(root)
    _assert_directory_chain(logical, allow_missing_tail=False)
    files: list[Path] = []
    for item in logical.rglob("*"):
        value = item.lstat()
        require(not stat.S_ISLNK(value.st_mode) and not _is_reparse(value), "Skill tree contains an alias")
        if stat.S_ISDIR(value.st_mode):
            continue
        require(stat.S_ISREG(value.st_mode) and value.st_nlink == 1, "Skill tree contains an unsafe file")
        if "__pycache__" not in item.parts and not item.name.endswith((".pyc", ".pyo")):
            files.append(item)
    return sorted(files)


def tree_hash(root: Path) -> str:
    root = _logical_absolute(root)
    require(root.is_dir(), f"Skill root does not exist: {root}")
    digest = hashlib.sha256()
    for item in _skill_files(root):
        relative = item.relative_to(root).as_posix()
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        digest.update(item.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def install_skill(source: Path, target: Path, version: str = SCOUT_VERSION) -> dict[str, str]:
    source = _logical_absolute(source)
    target = _logical_absolute(target)
    require(source.is_dir(), "Scout source directory is missing")
    source_hash = tree_hash(source)
    _assert_directory_chain(target.parent, allow_missing_tail=True)
    target.parent.mkdir(parents=True, exist_ok=True)
    _assert_directory_chain(target.parent, allow_missing_tail=False)
    if target.exists() or target.is_symlink():
        value = target.lstat()
        require(
            stat.S_ISDIR(value.st_mode)
            and not stat.S_ISLNK(value.st_mode)
            and not _is_reparse(value),
            "Skill target is not a physical directory",
        )
    if target.is_dir() and tree_hash(target) == source_hash:
        return {"status": "unchanged", "version": version, "hash": source_hash}
    token = uuid.uuid4().hex
    staged = target.parent / f".{target.name}.install-{token}"
    rollback = target.parent / f".{target.name}.rollback-{token}"
    try:
        shutil.copytree(source, staged, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo"))
        require(tree_hash(staged) == source_hash, "staged Skill hash mismatch")
        if target.exists():
            os.replace(target, rollback)
        os.replace(staged, target)
        require(tree_hash(target) == source_hash, "installed Skill hash mismatch")
        if rollback.exists():
            shutil.rmtree(rollback)
        return {"status": "installed", "version": version, "hash": source_hash}
    except Exception:
        if target.exists() and rollback.exists():
            shutil.rmtree(target)
        if rollback.exists() and not target.exists():
            os.replace(rollback, target)
        if staged.exists():
            shutil.rmtree(staged)
        raise


def self_test() -> None:
    require(
        normalize_remote("https://example.invalid/owner/repo.git")
        == normalize_remote("git@example.invalid:owner/repo.git"),
        "normalized remote mismatch",
    )
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary)
        non_git = root / "plain"
        non_git.mkdir()
        inspected = inspect_project(non_git, "示例目录", "host-plain")
        require(inspected["identity_kind"] == "host_local", "non-git identity kind mismatch")
        require(inspected["eligibility"] == "ineligible", "non-git eligibility mismatch")

        source = root / "skill-src"
        source.mkdir()
        (source / "SKILL.md").write_text("---\nname: example\ndescription: example\n---\n", encoding="utf-8")
        target = root / "skill-dst"
        first = install_skill(source, target, BOOTSTRAP_VERSION)
        require(first["status"] == "installed", "first skill install status mismatch")
        second = install_skill(source, target, BOOTSTRAP_VERSION)
        require(second["status"] == "unchanged" and second["hash"] == first["hash"], "idempotent install mismatch")
    print(json.dumps({"status": "ok", "tests": 5}, ensure_ascii=False))


def main() -> int:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    inspect_parser = sub.add_parser("inspect-project")
    inspect_parser.add_argument("--path", required=True)
    inspect_parser.add_argument("--display-name", required=True)
    inspect_parser.add_argument("--host-project-ref", required=True)
    install_parser = sub.add_parser("install-scout")
    install_parser.add_argument("--source", required=True)
    install_parser.add_argument("--target", required=True)
    generic_install_parser = sub.add_parser("install-skill")
    generic_install_parser.add_argument("--source", required=True)
    generic_install_parser.add_argument("--target", required=True)
    generic_install_parser.add_argument("--version", required=True)
    sub.add_parser("self-test")
    args = parser.parse_args()
    try:
        if args.command == "inspect-project":
            print(json.dumps(inspect_project(Path(args.path), args.display_name, args.host_project_ref), ensure_ascii=False, separators=(",", ":")))
        elif args.command == "install-scout":
            print(json.dumps(install_skill(Path(args.source), Path(args.target)), separators=(",", ":")))
        elif args.command == "install-skill":
            print(json.dumps(install_skill(Path(args.source), Path(args.target), args.version), separators=(",", ":")))
        else:
            self_test()
        return 0
    except (ContractError, json.JSONDecodeError) as exc:
        print(json.dumps({"status": "error", "message": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
