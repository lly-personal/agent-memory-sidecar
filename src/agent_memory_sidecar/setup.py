"""Single-source lly-memory skill installation, legacy cache pruning, and fast read-only doctor."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import stat
import sys
from typing import Any

from agent_memory_sidecar import __version__
from agent_memory_sidecar.errors import CoreError
from agent_memory_sidecar.fs_safe import (
    STATE_FILE_NAME,
    atomic_write_bytes,
    atomic_write_json,
    default_claude_home,
    default_state_dir,
    ensure_dir_inherit_acl,
    ensure_safe_file_target,
    exclusive_lock,
    is_symlink_or_reparse,
    sha256_bytes,
    sha256_file,
)
from agent_memory_sidecar.sync import (
    ANTIGRAVITY_FILE_MAX_BYTES,
    GLOBAL_SOURCE_REL,
    load_sync_state,
    read_host_current_sha256,
    render_host_payloads,
    split_antigravity_rules,
)

SKILL_NAME = "lly-memory"
REPO_SLUG = "lly-personal/agent-memory-sidecar"
ENTRY_SCRIPT = """#!/usr/bin/env python3
from __future__ import annotations
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from agent_memory_sidecar.cli import main

if __name__ == "__main__":
    raise SystemExit(main(daily_only=True))
"""


def find_skill_source() -> Path:
    pkg_dir = Path(__file__).resolve().parent
    bundled = pkg_dir / "_skill_bundle"
    if (bundled / "SKILL.md").is_file():
        return bundled
    repo_skills = pkg_dir.parents[1] / "skills" / SKILL_NAME
    if (repo_skills / "SKILL.md").is_file():
        return repo_skills
    raise CoreError("skill_source_missing", "Could not locate canonical skills/lly-memory/SKILL.md.")


def default_skill_roots(claude_home: Path | None = None) -> list[Path]:
    return [
        Path.home() / ".agents" / "skills",
        default_claude_home(claude_home) / "skills",
    ]


def install_skill(*, root: Path, source_dir: Path | None = None) -> dict[str, Any]:
    """Install single-source lly-memory skill + tiny stdlib-only -B -S runtime into <root>/lly-memory."""
    src = source_dir or find_skill_source()
    pkg_dir = Path(__file__).resolve().parent
    target_dir = root.expanduser() / SKILL_NAME
    ensure_dir_inherit_acl(root.expanduser())
    ensure_dir_inherit_acl(target_dir)
    ensure_dir_inherit_acl(target_dir / "agents")
    ensure_dir_inherit_acl(target_dir / "scripts")
    runtime_pkg = target_dir / "scripts" / "agent_memory_sidecar"
    ensure_dir_inherit_acl(runtime_pkg)

    skill_md = (src / "SKILL.md").read_bytes()
    atomic_write_bytes(target_dir / "SKILL.md", skill_md, boundary=target_dir)
    file_hashes = {"SKILL.md": sha256_bytes(skill_md)}

    openai_yaml_src = src / "agents" / "openai.yaml"
    if openai_yaml_src.is_file():
        yaml_bytes = openai_yaml_src.read_bytes()
        atomic_write_bytes(target_dir / "agents" / "openai.yaml", yaml_bytes, boundary=target_dir)
        file_hashes["agents/openai.yaml"] = sha256_bytes(yaml_bytes)

    entry_bytes = ENTRY_SCRIPT.encode("utf-8")
    atomic_write_bytes(target_dir / "scripts" / "agent-memory.py", entry_bytes, boundary=target_dir)
    file_hashes["scripts/agent-memory.py"] = sha256_bytes(entry_bytes)

    # Copy current v4 core .py files (tiny stdlib-only package) and prune stale v3 .py files.
    expected_py: set[str] = set()
    for py_file in sorted(pkg_dir.glob("*.py")):
        expected_py.add(py_file.name)
        py_bytes = py_file.read_bytes()
        atomic_write_bytes(runtime_pkg / py_file.name, py_bytes, boundary=target_dir)
        file_hashes[f"scripts/agent_memory_sidecar/{py_file.name}"] = sha256_bytes(py_bytes)
    for existing in list(runtime_pkg.glob("*.py")):
        if existing.name not in expected_py and not is_symlink_or_reparse(existing):
            existing.unlink()
    pycache = runtime_pkg / "__pycache__"
    if pycache.is_dir() and not is_symlink_or_reparse(pycache):
        shutil.rmtree(pycache)

    receipt = {
        "repository": REPO_SLUG,
        "skill": SKILL_NAME,
        "skill_version": __version__,
        "source_subtree": f"skills/{SKILL_NAME}",
        "files": file_hashes,
    }
    atomic_write_json(target_dir / "source.json", receipt)
    return {"skill_dir": str(target_dir), "version": __version__, "files": file_hashes}


def _rmtree_readonly(path: Path) -> None:
    def _clear_ro(func: Any, target: str, _exc: Any) -> None:
        p = Path(target)
        if not is_symlink_or_reparse(p):
            os.chmod(p, stat.S_IMODE(p.lstat().st_mode) | stat.S_IWUSR)
        func(target)

    if sys.version_info >= (3, 12):
        shutil.rmtree(path, onexc=_clear_ro)
    else:
        shutil.rmtree(path, onerror=_clear_ro)


def setup_workstation(
    *,
    apply: bool = False,
    global_rules_source: str | None = None,
    rebind_global_rules_source: bool = False,
    prune_legacy_cache: bool = False,
    state_dir: Path | None = None,
    skill_roots: list[Path] | None = None,
) -> dict[str, Any]:
    s_dir = default_state_dir(state_dir)
    roots = skill_roots if skill_roots is not None else default_skill_roots()
    state = load_sync_state(s_dir)

    resolved_source: str | None = state.get("editable_source_root")
    if global_rules_source:
        src_path = Path(global_rules_source).expanduser().resolve()
        if not (src_path / GLOBAL_SOURCE_REL).is_file():
            raise CoreError("source_not_found", f"Missing {GLOBAL_SOURCE_REL} under {src_path}")
        if resolved_source and Path(resolved_source).resolve() != src_path and not rebind_global_rules_source:
            raise CoreError(
                "global_binding_conflict",
                f"editable_source_root already bound to {resolved_source}. Pass --rebind-global-rules-source to switch.",
            )
        resolved_source = str(src_path)

    legacy_dirs = [d for d in (s_dir / "locks", s_dir / "sources", s_dir / "transactions") if d.exists() and not is_symlink_or_reparse(d)]

    if not apply:
        return {
            "mode": "dry_run",
            "version": __version__,
            "skill_targets": [str(r / SKILL_NAME) for r in roots],
            "editable_source_root": resolved_source,
            "legacy_cache_dirs": [str(d) for d in legacy_dirs],
        }

    installed: list[dict[str, Any]] = []
    pruned: list[str] = []
    with exclusive_lock(s_dir):
        # Reload latest state inside lock so concurrent sync updates are never clobbered.
        locked_state = load_sync_state(s_dir)
        locked_source: str | None = locked_state.get("editable_source_root")
        if global_rules_source:
            src_path = Path(global_rules_source).expanduser().resolve()
            if not (src_path / GLOBAL_SOURCE_REL).is_file():
                raise CoreError("source_not_found", f"Missing {GLOBAL_SOURCE_REL} under {src_path}")
            if locked_source and Path(locked_source).resolve() != src_path and not rebind_global_rules_source:
                raise CoreError(
                    "global_binding_conflict",
                    f"editable_source_root already bound to {locked_source}. Pass --rebind-global-rules-source to switch.",
                )
            locked_source = str(src_path)
        for r in roots:
            installed.append(install_skill(root=r))
        if locked_source and locked_source != locked_state.get("editable_source_root"):
            locked_state["editable_source_root"] = locked_source
            atomic_write_json(s_dir / STATE_FILE_NAME, locked_state)
        resolved_source = locked_source
        if prune_legacy_cache:
            for d in (s_dir / "locks", s_dir / "sources", s_dir / "transactions"):
                if d.is_dir() and not is_symlink_or_reparse(d):
                    _rmtree_readonly(d)
                    pruned.append(str(d))

    return {
        "mode": "apply",
        "version": __version__,
        "installed_skills": installed,
        "editable_source_root": resolved_source,
        "pruned_legacy_cache": pruned,
    }


def run_doctor(
    *,
    state_dir: Path | None = None,
    skill_roots: list[Path] | None = None,
) -> dict[str, Any]:
    """Fast, zero-subprocess read-only health check across installed skills and enrolled hosts."""
    s_dir = default_state_dir(state_dir)
    roots = skill_roots if skill_roots is not None else default_skill_roots()
    issues: list[dict[str, Any]] = []

    # 1. Skill receipt & entry check.
    skills_status: list[dict[str, Any]] = []
    for r in roots:
        sdir = r.expanduser() / SKILL_NAME
        skill_md = sdir / "SKILL.md"
        entry = sdir / "scripts" / "agent-memory.py"
        receipt_path = sdir / "source.json"
        ok = skill_md.is_file() and entry.is_file() and receipt_path.is_file()
        ver = None
        if ok:
            try:
                receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
                ver = receipt.get("skill_version")
                tracked = receipt.get("files") or {}
                if not isinstance(tracked, dict):
                    ok = False
                    issues.append({"severity": "error", "kind": "skill_receipt_corrupt", "path": str(receipt_path)})
                else:
                    sdir_res = sdir.resolve()
                    for rel_path, expected_sha in sorted(tracked.items()):
                        if not isinstance(rel_path, str) or not isinstance(expected_sha, str) or not rel_path:
                            ok = False
                            issues.append({"severity": "error", "kind": "skill_receipt_corrupt", "path": str(receipt_path)})
                            continue
                        candidate = sdir / rel_path
                        try:
                            cand_res = candidate.resolve()
                            inside = cand_res.is_relative_to(sdir_res)
                        except OSError:
                            inside = False
                        if not inside or is_symlink_or_reparse(candidate):
                            ok = False
                            issues.append({"severity": "error", "kind": "skill_unsafe_path", "path": str(candidate)})
                            continue
                        if not candidate.is_file():
                            ok = False
                            issues.append({"severity": "error", "kind": "skill_file_missing", "path": str(candidate)})
                        elif sha256_file(candidate) != expected_sha:
                            ok = False
                            issues.append({"severity": "error", "kind": "skill_hash_mismatch", "path": str(candidate)})
            except (OSError, json.JSONDecodeError):
                ok = False
                issues.append({"severity": "error", "kind": "skill_receipt_corrupt", "path": str(receipt_path)})
        else:
            issues.append({"severity": "warn", "kind": "skill_not_installed", "path": str(sdir)})
        skills_status.append({"path": str(sdir), "ok": ok, "version": ver})

    # 2. Global source & 4-host parity check (never crash doctor on symlink or >24 KB shard errors).
    state = load_sync_state(s_dir)
    editable = state.get("editable_source_root")
    source_bytes: bytes | None = None
    if editable:
        src_file = Path(editable).expanduser() / GLOBAL_SOURCE_REL
        if src_file.is_file():
            try:
                ensure_safe_file_target(src_file)
                source_bytes = src_file.read_bytes()
            except CoreError as exc:
                issues.append({"severity": "error", "kind": exc.code, "path": str(src_file)})
        else:
            issues.append({"severity": "error", "kind": "editable_source_missing", "path": str(src_file)})

    hosts_status: dict[str, dict[str, Any]] = {}
    targets = dict(state.get("targets") or {})
    bindings = dict(state.get("bindings") or {})
    for host, raw_root in targets.items():
        t_root = Path(raw_root).expanduser()
        cur_sha: str | None = None
        desired_sha: str | None = None
        try:
            cur_sha = read_host_current_sha256(host, t_root)
            if source_bytes is not None:
                desired_sha = render_host_payloads(host, source_bytes)[1]
            else:
                desired_sha = (bindings.get(host) or {}).get("target_file_sha256")
            in_sync = (cur_sha is not None and cur_sha == desired_sha)
        except CoreError as exc:
            in_sync = False
            issues.append({"severity": "error", "kind": exc.code, "host": host, "target_root": str(t_root)})
        if not in_sync and not any(i.get("host") == host and i["severity"] == "error" for i in issues):
            issues.append({"severity": "warn", "kind": "host_out_of_sync", "host": host, "target_root": str(t_root)})
        override = t_root / "AGENTS.override.md"
        if host in ("codex", "pi") and override.is_file() and override.stat().st_size > 0:
            issues.append({"severity": "warn", "kind": "override_shadowing", "host": host, "path": str(override)})
        hosts_status[host] = {"target_root": str(t_root), "in_sync": in_sync, "current_sha256": cur_sha}

    antigravity_shards = None
    if source_bytes is not None and "antigravity" in targets:
        try:
            c_bytes, r_bytes = split_antigravity_rules(source_bytes)
            antigravity_shards = {
                "01-global-charter.md": len(c_bytes),
                "02-confirmed-rules.md": len(r_bytes),
                "limit": ANTIGRAVITY_FILE_MAX_BYTES,
            }
        except CoreError as exc:
            issues.append({"severity": "error", "kind": exc.code, "host": "antigravity"})

    legacy_cache = [str(d) for d in (s_dir / "locks", s_dir / "sources", s_dir / "transactions") if d.exists()]
    if legacy_cache:
        issues.append({"severity": "info", "kind": "legacy_v3_cache_present", "paths": legacy_cache, "hint": "Run `agent-memory setup --apply --prune-legacy-cache` to clean."})

    healthy = not any(i["severity"] == "error" for i in issues)
    return {
        "version": __version__,
        "healthy": healthy,
        "editable_source_root": editable,
        "skills": skills_status,
        "hosts": hosts_status,
        "antigravity_shards": antigravity_shards,
        "issues": issues,
    }
