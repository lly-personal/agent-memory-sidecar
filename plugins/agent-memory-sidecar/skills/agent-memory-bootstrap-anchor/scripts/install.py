#!/usr/bin/env python3
"""Single-source thin installer verifying one immutable GitHub Release before Core setup."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path, PurePosixPath
from typing import Any, Callable

CONTRACT = "agent_memory_release_resolution_v2"
MANIFEST_CONTRACT = "agent_memory_public_release_manifest_v1"
DEFAULT_REPO = "lly-personal/agent-memory-sidecar"
TAG_RE = re.compile(r"^v[0-9]+\.[0-9]+\.[0-9]+(?:[A-Za-z0-9.-]+)?$")
SHA40_RE = re.compile(r"^[0-9a-f]{40}$")
Runner = Callable[[list[str]], subprocess.CompletedProcess[str]]


class InstallError(ValueError):
    def __init__(self, code: str, *, status: str = "release_resolution_blocked", detail: Any = None) -> None:
        super().__init__(code)
        self.code, self.status, self.detail = code, status, detail

def _require(condition: bool, code: str, **kwargs: Any) -> None:
    if not condition:
        raise InstallError(code, **kwargs)

def _run(command: list[str]) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise InstallError(f"command_failed:{command[0]}") from exc

def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()

def _is_alias(path: Path) -> bool:
    st = path.lstat()
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400))

def _parse_detail(res: subprocess.CompletedProcess[str]) -> Any:
    raw = (res.stdout or res.stderr or "").strip()
    try:
        return json.loads(raw) if raw else None
    except json.JSONDecodeError:
        return raw[:400]


def _resolve_tag(repository: str, version: str | None, runner: Runner) -> str:
    if version:
        _require(TAG_RE.fullmatch(version) is not None, "invalid_release_tag")
        return version
    res = runner(["gh", "release", "list", "--repo", repository, "--exclude-drafts", "--exclude-pre-releases", "--limit", "1", "--json", "tagName"])
    _require(res.returncode == 0, "release_list_failed")
    items = json.loads(res.stdout or "[]")
    _require(isinstance(items, list) and len(items) == 1 and isinstance(items[0].get("tagName"), str), "no_stable_release")
    tag = items[0]["tagName"]
    _require(TAG_RE.fullmatch(tag) is not None, "invalid_release_tag")
    return tag


def _resolve_tag_commit(repository: str, tag: str, runner: Runner) -> str:
    res = runner(["gh", "api", f"repos/{repository}/git/ref/tags/{tag}"])
    _require(res.returncode == 0, "tag_ref_failed")
    obj = json.loads(res.stdout or "{}").get("object") or {}
    for _ in range(4):
        sha = str(obj.get("sha", "")).casefold()
        _require(SHA40_RE.fullmatch(sha) is not None, "tag_ref_invalid")
        if obj.get("type") == "commit":
            return sha
        _require(obj.get("type") == "tag", "tag_ref_invalid")
        tag_res = runner(["gh", "api", f"repos/{repository}/git/tags/{sha}"])
        _require(tag_res.returncode == 0, "tag_object_failed")
        obj = json.loads(tag_res.stdout or "{}").get("object") or {}
    raise InstallError("tag_ref_depth_exceeded")


def resolve_release(*, output: Path, repository: str = DEFAULT_REPO, version: str | None = None, runner: Runner | None = None) -> dict[str, Any]:
    run_fn = runner or _run
    out = Path(os.path.abspath(output.expanduser()))
    _require(not out.exists() and not out.is_symlink(), "output_already_exists")
    tag = _resolve_tag(repository, version, run_fn)
    meta_res = run_fn(["gh", "release", "view", tag, "--repo", repository, "--json", "tagName,isDraft,isPrerelease,isImmutable,assets"])
    _require(meta_res.returncode == 0, "release_view_failed")
    meta = json.loads(meta_res.stdout or "{}")
    _require(meta.get("tagName") == tag and meta.get("isDraft") is False and meta.get("isPrerelease") is False, "release_not_stable")
    _require(meta.get("isImmutable") is True, "release_not_immutable")
    tag_commit = _resolve_tag_commit(repository, tag, run_fn)
    out.mkdir(parents=True, exist_ok=False)
    try:
        dl = run_fn(["gh", "release", "download", tag, "--repo", repository, "--dir", str(out)])
        _require(dl.returncode == 0, "release_download_failed")
        sums_path, manifest_path = out / "SHA256SUMS", out / "release-manifest.json"
        _require(sums_path.is_file() and not _is_alias(sums_path), "checksums_missing")
        _require(manifest_path.is_file() and not _is_alias(manifest_path), "manifest_missing")
        verified_files, verified_paths = {}, {}
        for line in sums_path.read_text(encoding="utf-8").splitlines():
            m = re.fullmatch(r"([0-9a-f]{64})  (.+)", line)
            _require(m is not None, "checksums_malformed")
            expected_sha, parsed = m.group(1), PurePosixPath(m.group(2))
            _require(not parsed.is_absolute() and all(p not in {"", ".", ".."} for p in parsed.parts), "checksums_path_unsafe")
            candidate = out / parsed.name if (out / parsed.name).is_file() else out / Path(*parsed.parts)
            _require(candidate.is_file() and not _is_alias(candidate), "asset_missing")
            _require(candidate.resolve().is_relative_to(out.resolve()), "asset_path_escape")
            _require(_sha256(candidate) == expected_sha, "asset_checksum_mismatch")
            _require(parsed.name not in verified_files, "checksums_duplicate")
            verified_files[parsed.name], verified_paths[parsed.name] = expected_sha, candidate
        _require("release-manifest.json" in verified_files, "manifest_unverified")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        _require(manifest.get("contract_version") == MANIFEST_CONTRACT and manifest.get("status") == "public_artifact_verified", "manifest_invalid")
        source = manifest.get("source") or {}
        _require(source.get("repository", "").rstrip("/").casefold() == f"https://github.com/{repository}".casefold() and source.get("ref") == tag, "manifest_source_mismatch")
        _require(str(source.get("commit", "")).casefold() == tag_commit, "manifest_commit_mismatch")
        artifacts = manifest.get("artifacts")
        _require(isinstance(artifacts, list) and bool(artifacts), "manifest_artifacts_invalid")
        wheel_names = []
        for item in artifacts:
            _require(isinstance(item, dict) and isinstance(item.get("path"), str), "manifest_artifacts_invalid")
            name = PurePosixPath(item["path"]).name
            _require(verified_files.get(name) == item.get("sha256"), "manifest_artifact_mismatch")
            if name.startswith("agent_memory_sidecar-") and name.endswith(".whl"):
                wheel_names.append(name)
        _require(len(wheel_names) == 1, "wheel_missing")
        wheel_name = wheel_names[0]
        expected_ver = tag[1:] if tag.startswith("v") else tag
        _require(wheel_name.startswith(f"agent_memory_sidecar-{expected_ver}-"), "wheel_version_mismatch")
        return {"contract_version": CONTRACT, "status": "verified", "repository": repository, "tag": tag, "commit": tag_commit, "output_dir": str(out), "wheel": str(verified_paths[wheel_name]), "wheel_sha256": verified_files[wheel_name]}
    except Exception:
        shutil.rmtree(out, ignore_errors=True)
        raise


def bootstrap(*, repository: str = DEFAULT_REPO, version: str | None = None, apply: bool = False, l1_only: bool = False, global_rules_source: str | None = None, python_exe: str = sys.executable, runner: Runner | None = None) -> dict[str, Any]:
    run_fn = runner or _run
    stage_parent = Path(tempfile.mkdtemp(prefix="agent-memory-install-"))
    try:
        resolved = resolve_release(output=stage_parent / "release", repository=repository, version=version, runner=run_fn)
        result: dict[str, Any] = {"contract_version": CONTRACT, "status": "planned", "tag": resolved["tag"], "commit": resolved["commit"], "wheel_sha256": resolved["wheel_sha256"], "setup": None, "doctor": None}
        if not apply:
            return result
        pip_res = run_fn([python_exe, "-m", "pip", "install", "--no-deps", "--upgrade", resolved["wheel"]])
        _require(pip_res.returncode == 0, "wheel_install_failed", detail=_parse_detail(pip_res))
        if l1_only:
            result["status"] = "installed_l1_only"
            return result
        setup_cmd = [python_exe, "-B", "-m", "agent_memory_sidecar", "setup", "--apply"]
        if global_rules_source:
            setup_cmd.extend(["--global-rules-source", global_rules_source])
        setup_res = run_fn(setup_cmd)
        _require(setup_res.returncode == 0, "core_setup_failed", status="installed_setup_failed", detail=_parse_detail(setup_res))
        doc_res = run_fn([python_exe, "-B", "-m", "agent_memory_sidecar", "doctor"])
        _require(doc_res.returncode == 0, "core_doctor_failed", status="installed_setup_failed", detail=_parse_detail(doc_res))
        result.update({"status": "installed", "setup": json.loads(setup_res.stdout), "doctor": json.loads(doc_res.stdout)})
        return result
    finally:
        shutil.rmtree(stage_parent, ignore_errors=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify an immutable Agent Memory Release and optionally install Core.")
    sub = parser.add_subparsers(dest="command", required=True)
    res_p = sub.add_parser("resolve", help="Download and verify an immutable Release into a new directory.")
    res_p.add_argument("--output", type=Path, required=True)
    res_p.add_argument("--repository", default=DEFAULT_REPO)
    res_p.add_argument("--version", default=None)
    boot_p = sub.add_parser("bootstrap", help="Verify, install Core wheel, and optionally run Codex setup/doctor.")
    boot_p.add_argument("--repository", default=DEFAULT_REPO)
    boot_p.add_argument("--version", default=None)
    boot_p.add_argument("--apply", action="store_true")
    boot_p.add_argument("--l1-only", action="store_true", help="Install Core wheel only without running shared lly-memory skill setup.")
    boot_p.add_argument("--global-rules-source", default=None)
    args = parser.parse_args(argv)
    try:
        data = resolve_release(output=args.output, repository=args.repository, version=args.version) if args.command == "resolve" else bootstrap(repository=args.repository, version=args.version, apply=args.apply, l1_only=args.l1_only, global_rules_source=args.global_rules_source)
        print(json.dumps(data, ensure_ascii=False, separators=(",", ":")))
        return 0
    except (InstallError, OSError, json.JSONDecodeError, KeyError) as exc:
        status = exc.status if isinstance(exc, InstallError) else "release_resolution_blocked"
        payload: dict[str, Any] = {"contract_version": CONTRACT, "status": status, "error": str(exc)}
        if isinstance(exc, InstallError) and exc.detail is not None:
            payload["detail"] = exc.detail
        print(json.dumps(payload, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
