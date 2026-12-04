from __future__ import annotations

import hashlib
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from . import __version__
from .errors import CoreError
from .file_security import (
    assert_physical_directory_chain,
    assert_physical_regular_file,
    logical_absolute,
    prepare_store_parent,
    read_physical_regular_bytes,
    run_safe_git,
)
from .identity import ProjectIdentity
from .instruction_sync import (
    CONTRACT as SYNC_CONTRACT,
    HOST_ENV,
    _desired_files,
    _host_matches,
    _host_state_hash,
    _is_managed_snapshot,
    _json as canonical_json_bytes,
    _read_host_files,
    default_state_dir,
)
from .instructions import InstructionRepository, assert_physical_directory, atomic_write, read_document
from .legacy_store import inspect_legacy_store
from .skill import (
    CLI_ENTRY,
    LEGACY_SKILL_NAME,
    SKILL_NAME,
    SkillSnapshot,
    default_claude_skill_root,
    default_shared_skill_root,
    discard_skill_snapshot,
    install_skill,
    installed_skill_sha256,
    looks_like_sidecar_skill,
    plan_skill_install,
    restore_skill,
    snapshot_skill,
    stage_legacy_skill_removal,
)


def codex_home() -> Path:
    configured = os.environ.get("CODEX_HOME")
    return logical_absolute(configured if configured else Path.home() / ".codex")


def store_path() -> Path:
    """Legacy Codex SQLite store path (inspected read-only for v2->v3 decommission)."""
    return codex_home() / "agent-memory-sidecar" / "memory.sqlite"


def hooks_path() -> Path:
    return codex_home() / "hooks.json"


def runtime_root() -> Path:
    return codex_home() / "agent-memory-sidecar" / "runtime"


def effective_state_dir(state_dir: Path | str | None = None) -> Path:
    return default_state_dir(state_dir)


def effective_skill_roots(*, state_dir: Path | str | None = None) -> list[Path]:
    del state_dir
    roots = [default_shared_skill_root()]
    claude_skills = default_claude_skill_root()
    if claude_skills.parent.is_dir() or "CLAUDE_CONFIG_DIR" in os.environ:
        if claude_skills != roots[0]:
            roots.append(claude_skills)
    return roots


def pending_transactions(
    *,
    target_store: Path | None = None,
    sync_state_dir: Path | None = None,
    host_homes: dict[str, Path] | None = None,
) -> list[str]:
    """Read-only check for interrupted rule or global-sync recovery journals across all enrolled homes."""
    pending: list[str] = []
    state = effective_state_dir(sync_state_dir)
    legacy_store = logical_absolute(target_store or store_path())
    homes = host_homes
    if homes is None:
        try:
            saved_doc, _ = _read_sync_config(state)
            homes = _candidate_host_homes(saved_doc)
        except CoreError:
            homes = {}
    tx_roots = {
        state / "transactions",
        legacy_store.parent / "transactions",
        *(h / "agent-memory-sidecar" / "transactions" for h in homes.values()),
    }
    for tx_root in sorted(tx_roots, key=lambda p: str(p)):
        tx_stat = assert_physical_directory_chain(
            tx_root,
            allow_missing_tail=True,
            unsafe_code="store_unsafe",
        )
        if tx_stat is not None:
            try:
                for item in sorted(tx_root.iterdir()):
                    if item.is_dir() and not item.name.startswith((".cleanup-tx_", ".staging-tx_")):
                        pending.append(str(item))
            except OSError:
                pending.append(str(tx_root))
    sync_journal = state / "instruction-sync-recovery.json"
    if (
        assert_physical_regular_file(
            sync_journal,
            allow_missing=True,
            allow_missing_parent=True,
            unsafe_code="store_unsafe",
        )
        is not None
    ):
        pending.append(str(sync_journal))
    return pending


def _is_sidecar_hook_command(raw_cmd: str, *, expected_runtime_dir: Path, recorded_artifact: Path | None) -> bool:
    if "runtime-hook" not in raw_cmd:
        return False
    try:
        tokens = shlex.split(raw_cmd, posix=(os.name != "nt"))
    except ValueError:
        return False
    cleaned = [
        tok[1:-1] if (os.name == "nt" and len(tok) >= 2 and tok[0] == tok[-1] == '"') else tok
        for tok in tokens
    ]
    if len(cleaned) < 3 or cleaned[2] != "runtime-hook":
        return False
    artifact_cand = Path(cleaned[1]).resolve(strict=False)
    if recorded_artifact is not None and artifact_cand == recorded_artifact.resolve(strict=False):
        return True
    return (
        artifact_cand.parent == expected_runtime_dir.resolve(strict=False)
        and artifact_cand.name.startswith("agent-memory-")
        and artifact_cand.name.endswith(".pyz")
    )


def _strip_sidecar_hooks(
    existing: dict[str, Any],
    *,
    expected_runtime_dir: Path,
    recorded_artifact: Path | None = None,
) -> tuple[dict[str, Any], int]:
    if not existing:
        return {}, 0
    hooks_map = existing.get("hooks")
    if not isinstance(hooks_map, dict):
        return dict(existing), 0
    removed_count = 0
    new_hooks_map: dict[str, Any] = {}
    for event_name, entries in hooks_map.items():
        if event_name not in {"UserPromptSubmit", "SessionStart"} or not isinstance(entries, list):
            new_hooks_map[event_name] = entries
            continue
        kept_entries = []
        for entry in entries:
            if not isinstance(entry, dict) or not isinstance(entry.get("hooks"), list):
                kept_entries.append(entry)
                continue
            kept_cmds = []
            for item in entry["hooks"]:
                if isinstance(item, dict) and item.get("type") == "command":
                    cmd_str = str(item.get("commandWindows") or item.get("command") or "")
                    if _is_sidecar_hook_command(
                        cmd_str,
                        expected_runtime_dir=expected_runtime_dir,
                        recorded_artifact=recorded_artifact,
                    ):
                        removed_count += 1
                        continue
                kept_cmds.append(item)
            if kept_cmds:
                kept_entries.append({**entry, "hooks": kept_cmds})
        if kept_entries:
            new_hooks_map[event_name] = kept_entries

    updated_doc = {k: v for k, v in existing.items() if k != "hooks"}
    if new_hooks_map:
        updated_doc["hooks"] = new_hooks_map
    return updated_doc, removed_count


def _read_sync_config(state: Path) -> tuple[dict[str, Any], bytes | None]:
    cfg_path = state / "instruction-sync.json"
    existed, raw = read_physical_regular_bytes(
        cfg_path,
        allow_missing_parent=True,
        unsafe_code="instruction_sync_state_invalid",
    )
    if not existed:
        return {}, None
    try:
        doc = json.loads(raw.decode("utf-8"))
        if not isinstance(doc, dict):
            raise ValueError("object required")
        return doc, raw
    except (UnicodeError, ValueError) as exc:
        raise CoreError("instruction_sync_state_invalid", "instruction-sync.json is invalid", path=str(cfg_path)) from exc


def _candidate_host_homes(saved: dict[str, Any]) -> dict[str, Path]:
    homes: dict[str, Path] = {}
    raw_targets = saved.get("targets")
    if isinstance(raw_targets, dict):
        for name, val in raw_targets.items():
            if name in HOST_ENV and isinstance(val, str) and val.strip():
                homes[name] = logical_absolute(val)
    if "codex" not in homes and codex_home().is_dir():
        homes["codex"] = codex_home()
    pi_default = logical_absolute(os.environ.get("PI_CODING_AGENT_DIR") or (Path.home() / ".pi" / "agent"))
    if "pi" not in homes and pi_default.is_dir():
        homes["pi"] = pi_default
    return homes


def _assert_no_unpublished_legacy_rules(
    *,
    canonical_source_root: Path,
    state: Path,
    host_homes: dict[str, Path],
) -> None:
    canonical_doc = read_document(path=canonical_source_root / "global" / "AGENTS.md", target="global_agents")
    canonical_hashes = {r.rule_id: r.content_sha256 for r in canonical_doc.rules}

    # Check enrolled host live instruction projections (fail closed on parse errors)
    for host_name, home in host_homes.items():
        if host_name == "antigravity":
            cand = home / "config" / "rules" / "02-confirmed-rules.md"
        elif host_name == "claude":
            cand = home / "CLAUDE.md"
        else:
            cand = home / "AGENTS.md"
        if not cand.is_file():
            continue
        raw = cand.read_bytes()
        if host_name == "antigravity" and raw.startswith(b"---\n"):
            parts = raw.split(b"---\n", 2)
            if len(parts) == 3:
                raw = parts[2].lstrip(b"\n")
        if host_name == "antigravity":
            from .instructions import read_document_bytes

            parsed = read_document_bytes(data=raw, path=cand, target="global_agents")
            host_rules = parsed.rules
        else:
            snap = read_document(path=cand, target="global_agents")
            host_rules = snap.rules
        missing = [
            r.rule_id
            for r in host_rules
            if canonical_hashes.get(r.rule_id) != r.content_sha256
        ]
        if missing:
            raise CoreError(
                "unpublished_legacy_rule_detected",
                "Local host instructions contain confirmed rules not present in the selected global source; reconcile before setup --apply",
                host=host_name,
                path=str(cand),
                rule_ids=missing,
            )

    # Check active synchronized snapshot under state/sources (fail closed on parse or content mismatch)
    active_commit = _active_snapshot_commit(state)
    sources_dir = state / "sources"
    if active_commit and sources_dir.is_dir() and not sources_dir.is_symlink():
        for snap_agents in sorted(sources_dir.glob(f"*/{active_commit}/global/AGENTS.md")):
            if snap_agents.is_symlink() or not snap_agents.is_file():
                continue
            snap = read_document(path=snap_agents, target="global_agents")
            missing = [
                r.rule_id
                for r in snap.rules
                if canonical_hashes.get(r.rule_id) != r.content_sha256
            ]
            if missing:
                raise CoreError(
                    "unpublished_legacy_rule_detected",
                    "Active synchronized snapshot contains rules absent or modified from global/AGENTS.md",
                    snapshot=str(snap_agents),
                    rule_ids=missing,
                )


def _active_snapshot_commit(state: Path) -> str | None:
    saved, _ = _read_sync_config(state)
    val = saved.get("source_commit")
    return str(val) if isinstance(val, str) and val else None


def setup(
    *,
    apply: bool,
    identity: ProjectIdentity,
    global_rules_source: Path | str | None = None,
    allow_global_source_rebind: bool = False,
    state_dir: Path | str | None = None,
) -> dict[str, Any]:
    if allow_global_source_rebind and global_rules_source is None:
        raise CoreError("global_rebind_source_missing", "an explicit global source is required for rebinding")

    state = effective_state_dir(state_dir)
    saved, config_before = _read_sync_config(state)
    host_homes = _candidate_host_homes(saved)
    dirty = pending_transactions(sync_state_dir=state, host_homes=host_homes)
    if dirty:
        raise CoreError(
            "pending_transaction_present",
            "interrupted rule or sync transaction detected; original files retained without mutation",
            pending_transactions=dirty,
            next_action="Inspect the listed journal paths and complete recovery before rerunning setup --apply.",
        )

    # Read-only inspect all legacy per-host SQLite stores (blocking pre-Core-v1 schemas)
    legacy_stores: dict[str, dict[str, Any]] = {}
    for host_name, home in host_homes.items():
        legacy_file = home / "agent-memory-sidecar" / "memory.sqlite"
        info = inspect_legacy_store(legacy_file)
        if info is not None:
            legacy_stores[host_name] = info

    recorded_artifact: Path | None = None
    codex_legacy = legacy_stores.get("codex")
    if codex_legacy and isinstance(codex_legacy.get("runtime_installation"), dict):
        art_raw = codex_legacy["runtime_installation"].get("artifact_path")
        if isinstance(art_raw, str) and art_raw:
            recorded_artifact = Path(art_raw)

    existing_hooks, existing_hook_bytes = _read_hooks()
    cleaned_hooks, removed_hook_count = _strip_sidecar_hooks(
        existing_hooks,
        expected_runtime_dir=runtime_root(),
        recorded_artifact=recorded_artifact,
    )

    # Resolve editable global source root
    explicit_source = logical_absolute(global_rules_source) if global_rules_source is not None else None
    saved_editable = (
        logical_absolute(saved["editable_source_root"])
        if isinstance(saved.get("editable_source_root"), str) and saved["editable_source_root"].strip()
        else None
    )
    legacy_non_snapshot: Path | None = None
    for info in legacy_stores.values():
        gb = info.get("global_binding")
        if isinstance(gb, dict) and isinstance(gb.get("source_root"), str):
            cand = logical_absolute(gb["source_root"])
            if not _is_managed_snapshot(cand, state) and cand.is_dir():
                legacy_non_snapshot = cand
                break

    editable_root = explicit_source or saved_editable or legacy_non_snapshot
    if explicit_source is not None and saved_editable is not None and explicit_source != saved_editable and not allow_global_source_rebind:
        raise CoreError("global_binding_mismatch", "setup cannot silently replace the bound editable global source")

    global_plan: dict[str, Any] | None = None
    if editable_root is not None:
        global_plan = _global_materialization_plan(
            source_root=editable_root,
            saved=saved,
            legacy_stores=legacy_stores,
            allow_source_rebind=allow_global_source_rebind,
        )
        _assert_no_unpublished_legacy_rules(
            canonical_source_root=editable_root,
            state=state,
            host_homes=host_homes,
        )
    elif legacy_stores:
        snapshot_src: Path | None = None
        if isinstance(saved.get("source_root"), str) and saved["source_root"].strip():
            cand_snap = logical_absolute(saved["source_root"])
            if (cand_snap / "global" / "AGENTS.md").is_file():
                snapshot_src = cand_snap
        if snapshot_src is None:
            for info in legacy_stores.values():
                gb = info.get("global_binding")
                if isinstance(gb, dict) and isinstance(gb.get("source_root"), str):
                    cand_snap = logical_absolute(gb["source_root"])
                    if (cand_snap / "global" / "AGENTS.md").is_file():
                        snapshot_src = cand_snap
                        break
        if snapshot_src is not None:
            _assert_no_unpublished_legacy_rules(
                canonical_source_root=snapshot_src,
                state=state,
                host_homes=host_homes,
            )
        elif any(isinstance(info.get("global_binding"), dict) for info in legacy_stores.values()):
            raise CoreError(
                "global_source_missing",
                "legacy global bindings require --global-rules-source or an intact source snapshot before migration",
            )

    skill_roots = effective_skill_roots(state_dir=state_dir)
    skill_plans = [plan_skill_install(root=r) for r in skill_roots]

    legacy_skill_candidates = [
        codex_home() / "skills" / LEGACY_SKILL_NAME,
        default_shared_skill_root() / LEGACY_SKILL_NAME,
    ]
    legacy_skills_to_retire = [
        str(p) for p in dict.fromkeys(legacy_skill_candidates) if looks_like_sidecar_skill(p)
    ]

    plan = {
        "version": __version__,
        "state_dir": str(state),
        "skills": [sp.to_dict() for sp in skill_plans],
        "skill": skill_plans[0].to_dict(),
        "legacy_decommission": {
            "hooks_path": str(hooks_path()),
            "sidecar_hooks_removed": removed_hook_count,
            "legacy_stores_migrated": [info["path"] for info in legacy_stores.values()],
            "legacy_skills_retired": legacy_skills_to_retire,
        },
        "global": global_plan,
    }
    if not apply:
        return {"status": "ready", "applied": False, "plan": plan}

    pkg_commit, pkg_clean, pkg_tag = _package_git_metadata(_package_root())
    skill_snapshots: list[SkillSnapshot] = []
    legacy_snapshots: list[SkillSnapshot] = []
    old_codex_agents: bytes | None = None
    wrote_codex_agents = False
    wrote_config = False
    wrote_hooks = False
    committed = False

    lock_targets = [
        state / "instruction-sync.json",
        state / "instruction-sync-recovery.json",
        hooks_path(),
        codex_home() / "AGENTS.md",
        *([Path(str(global_plan["source_path"]))] if global_plan else []),
    ]
    repo = InstructionRepository(state_dir=state)
    with repo.lock_paths(lock_targets):
        try:
            fresh_saved, fresh_cfg_bytes = _read_sync_config(state)
            del fresh_saved
            _, fresh_hook_bytes = _read_hooks()
            if fresh_cfg_bytes != config_before or fresh_hook_bytes != existing_hook_bytes:
                raise CoreError(
                    "setup_concurrent_modification",
                    "configuration or hooks.json changed while waiting for the setup lock; retry setup",
                )
            cur_codex_existed = False
            cur_codex_bytes = b""
            if global_plan:
                cur_codex_existed, cur_codex_bytes = read_physical_regular_bytes(
                    Path(str(global_plan["target_path"])),
                    allow_missing_parent=True,
                    unsafe_code="instruction_target_unsafe",
                )
                cur_codex_sha = hashlib.sha256(cur_codex_bytes).hexdigest()
                if (
                    cur_codex_existed != bool(global_plan["target_existed"])
                    or cur_codex_sha != str(global_plan["target_before_sha256"])
                ):
                    raise CoreError(
                        "setup_concurrent_modification",
                        "Codex AGENTS.md changed after setup planning; retry setup",
                    )

            from .rule_journal import FileTransactionCoordinator, PlannedWrite

            planned_writes: list[PlannedWrite] = []
            # 1. Prepare journaled write forinstruction-sync.json + Codex AGENTS.md together
            if global_plan and global_plan["materialize"]:
                target_path = Path(str(global_plan["target_path"]))
                old_codex_agents = cur_codex_bytes if cur_codex_existed else None
                _src_existed, src_bytes = read_physical_regular_bytes(
                    Path(str(global_plan["source_path"])),
                    allow_missing_parent=False,
                    unsafe_code="global_source_unsafe",
                )
                if hashlib.sha256(src_bytes).hexdigest() != str(global_plan["source_file_sha256"]):
                    raise CoreError(
                        "setup_concurrent_modification",
                        "editable global/AGENTS.md changed during setup; retry setup",
                    )
                planned_writes.append(
                    PlannedWrite(
                        path=target_path,
                        existed=cur_codex_existed,
                        before=cur_codex_bytes,
                        after=src_bytes,
                    )
                )

            next_config = _build_migrated_sync_config(
                saved=saved,
                host_homes=host_homes,
                legacy_stores=legacy_stores,
                global_plan=global_plan,
                allow_source_rebind=allow_global_source_rebind,
            )
            if next_config:
                cfg_path = state / "instruction-sync.json"
                desired_cfg_bytes = canonical_json_bytes(next_config)
                if config_before != desired_cfg_bytes:
                    planned_writes.append(
                        PlannedWrite(
                            path=cfg_path,
                            existed=config_before is not None,
                            before=config_before or b"",
                            after=desired_cfg_bytes,
                        )
                    )

            if planned_writes:
                coordinator = FileTransactionCoordinator(
                    journal_root=state / "transactions",
                    repository=repo,
                )
                coordinator.apply_writes(writes=planned_writes, already_locked=True)
                wrote_codex_agents = any(w.path == Path(str(global_plan["target_path"])) for w in planned_writes) if global_plan else False
                wrote_config = any(w.path == (state / "instruction-sync.json") for w in planned_writes)

            # 3. Install shared lly-memory skill across active roots
            for r in skill_roots:
                skill_snapshots.append(snapshot_skill(root=r))
                install_skill(
                    root=r,
                    source_commit=pkg_commit if pkg_clean else None,
                    release_tag=pkg_tag if pkg_clean else None,
                )

            # 4. Retire legacy agent-memory skill copies
            for leg_str in legacy_skills_to_retire:
                legacy_snapshots.append(stage_legacy_skill_removal(Path(leg_str)))

            # 5. Strip only Sidecar hooks from ~/.codex/hooks.json (preserving unrelated user hooks)
            if removed_hook_count > 0:
                wrote_hooks = True
                if cleaned_hooks:
                    _write_hooks((json.dumps(cleaned_hooks, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
                else:
                    hooks_path().unlink(missing_ok=True)

            # 6. Verify full doctor health BEFORE retiring legacy SQLite stores and .pyz
            result = doctor(identity=identity, state_dir=state_dir)
            if result["status"] != "ok":
                raise CoreError(
                    "setup_verification_failed",
                    "setup completed writes but doctor verification failed; legacy stores retained",
                    doctor=result,
                )

            committed = True
        except BaseException:
            if not committed:
                if wrote_hooks:
                    try:
                        if existing_hook_bytes is None:
                            hooks_path().unlink(missing_ok=True)
                        else:
                            _write_hooks(existing_hook_bytes)
                    except OSError:
                        pass
                if wrote_codex_agents and global_plan:
                    try:
                        tpath = Path(str(global_plan["target_path"]))
                        if old_codex_agents is None:
                            tpath.unlink(missing_ok=True)
                        else:
                            atomic_write(tpath, old_codex_agents)
                    except OSError:
                        pass
                if wrote_config:
                    try:
                        cfg_path = state / "instruction-sync.json"
                        if config_before is None:
                            cfg_path.unlink(missing_ok=True)
                        else:
                            atomic_write(cfg_path, config_before)
                    except OSError:
                        pass
                for snap in reversed(skill_snapshots):
                    try:
                        restore_skill(snap)
                    except OSError:
                        pass
                for snap in reversed(legacy_snapshots):
                    try:
                        restore_skill(snap)
                    except OSError:
                        pass
            raise

    # 7. Post-commit retirement: remove migrated legacy SQLite stores, snapshots, and .pyz
    cleanup_warnings: list[str] = []
    for snap in skill_snapshots:
        discard_skill_snapshot(snap)
    for snap in legacy_snapshots:
        discard_skill_snapshot(snap)

    for info in legacy_stores.values():
        st_file = Path(info["path"])
        for candidate in (
            st_file,
            *(st_file.with_name(st_file.name + suffix) for suffix in ("-journal", "-wal", "-shm")),
        ):
            try:
                candidate.unlink(missing_ok=True)
            except OSError as exc:
                cleanup_warnings.append(f"{candidate}: {exc}")
        _prune_dir_if_empty(st_file.parent)

    rt_dir = runtime_root()
    if rt_dir.is_dir() and not rt_dir.is_symlink():
        for pyz in list(rt_dir.glob("agent-memory-*.pyz")):
            if not pyz.is_symlink():
                try:
                    pyz.unlink(missing_ok=True)
                except OSError as exc:
                    cleanup_warnings.append(f"{pyz}: {exc}")
        _prune_dir_if_empty(rt_dir)
        _prune_dir_if_empty(rt_dir.parent)

    out: dict[str, Any] = {
        "status": "ok",
        "applied": True,
        "plan": plan,
        "doctor": result,
    }
    if cleanup_warnings:
        out["cleanup_warnings"] = cleanup_warnings
    return out


def doctor(*, identity: ProjectIdentity, state_dir: Path | str | None = None) -> dict[str, Any]:
    errors: list[dict[str, Any]] = []
    state = effective_state_dir(state_dir)
    try:
        dirty = pending_transactions(sync_state_dir=state)
    except CoreError as exc:
        return {"status": "error", "errors": [exc.to_dict()], "state_dir": str(state)}
    if dirty:
        errors.append(
            {
                "code": "pending_transaction_present",
                "message": "interrupted rule or sync transaction detected; review and preserve originals before retrying",
                "pending_transactions": dirty,
            }
        )

    skill_roots = effective_skill_roots(state_dir=state_dir)
    skill_reports: list[dict[str, Any]] = []
    for root in skill_roots:
        sp = plan_skill_install(root=root)
        installed_sha = installed_skill_sha256(sp.path)
        skill_reports.append({"path": str(sp.path), "installed_sha256": installed_sha})
        if installed_sha != sp.canonical_sha256:
            errors.append(
                {
                    "code": "skill_installation_mismatch",
                    "message": "installed lly-memory Skill is missing or out of date; run agent-memory setup --apply",
                    "path": str(sp.path),
                }
            )
        else:
            entry = sp.path / CLI_ENTRY
            env = {k: v for k, v in os.environ.items() if k not in {"PYTHONPATH", "PYTHONHOME"}}
            try:
                probe = subprocess.run(
                    [sys.executable, "-B", "-S", str(entry), "--help"],
                    cwd=identity.cwd,
                    env=env,
                    capture_output=True,
                    encoding="utf-8",
                    timeout=30,
                )
                ok = probe.returncode == 0 and "{rule,digest,doctor}" in probe.stdout
            except (OSError, subprocess.TimeoutExpired, UnicodeError):
                ok = False
            if not ok:
                errors.append(
                    {
                        "code": "skill_cli_unavailable",
                        "message": "installed lly-memory Skill CLI cannot execute self-contained with -B -S",
                        "path": str(entry),
                    }
                )

    existing_hooks, _ = _read_hooks()
    _, leftover_hooks = _strip_sidecar_hooks(existing_hooks, expected_runtime_dir=runtime_root())
    if leftover_hooks > 0:
        errors.append(
            {
                "code": "legacy_hook_present",
                "message": "retired Sidecar runtime-hook remains in ~/.codex/hooks.json; run agent-memory setup --apply",
            }
        )

    for leg in {codex_home() / "skills" / LEGACY_SKILL_NAME, default_shared_skill_root() / LEGACY_SKILL_NAME}:
        if looks_like_sidecar_skill(leg):
            errors.append(
                {
                    "code": "legacy_skill_present",
                    "message": "legacy agent-memory Skill remains installed; run agent-memory setup --apply",
                    "path": str(leg),
                }
            )

    try:
        saved, _ = _read_sync_config(state)
    except CoreError as exc:
        return {"status": "error", "errors": [*errors, exc.to_dict()], "state_dir": str(state)}

    global_report: dict[str, Any] | None = None
    editable_raw = saved.get("editable_source_root")
    raw_targets = saved.get("targets") if isinstance(saved.get("targets"), dict) else {}
    if isinstance(editable_raw, str) and editable_raw.strip():
        editable_file = logical_absolute(editable_raw) / "global" / "AGENTS.md"
        synced_raw = saved.get("source_root")
        expected_sha = saved.get("source_file_sha256")
        authority_file = editable_file
        editable_behind = False
        if isinstance(synced_raw, str) and synced_raw.strip() and isinstance(expected_sha, str) and expected_sha:
            snap_file = logical_absolute(synced_raw) / "global" / "AGENTS.md"
            if snap_file.is_file() and editable_file.is_file():
                ed_sha = hashlib.sha256(editable_file.read_bytes()).hexdigest()
                sn_sha = hashlib.sha256(snap_file.read_bytes()).hexdigest()
                if ed_sha != expected_sha and sn_sha == expected_sha:
                    authority_file = snap_file
                    editable_behind = True
        targets = (
            {k: logical_absolute(v) for k, v in raw_targets.items() if k in HOST_ENV}
            if raw_targets
            else {"codex": codex_home()}
        )
        host_parity: dict[str, bool] = {}
        try:
            src_ok, src_bytes = read_physical_regular_bytes(
                authority_file,
                allow_missing_parent=False,
                unsafe_code="global_source_unsafe",
            )
            src_sha = hashlib.sha256(src_bytes).hexdigest() if src_ok else ""
            for hname, hhome in targets.items():
                if not src_ok:
                    host_parity[hname] = False
                    continue
                cur_files = _read_host_files(hhome, hname)
                desired_files = _desired_files(hname, src_bytes)
                host_parity[hname] = _host_matches(cur_files, desired_files)
            all_parity = bool(src_ok) and all(host_parity.values())
        except (OSError, CoreError):
            src_sha = ""
            all_parity = False
        global_report = {
            "editable_source": str(editable_file),
            "authority_source": str(authority_file),
            "editable_checkout_behind_synced": editable_behind,
            "source_sha256": f"sha256:{src_sha}" if src_sha else None,
            "full_document_parity": all_parity,
            "hosts": host_parity,
        }
        if not all_parity:
            errors.append(
                {
                    "code": "global_instruction_drift",
                    "message": "editable global/AGENTS.md and one or more enrolled hosts lost parity",
                    "hosts": host_parity,
                }
            )

    return {
        "status": "ok" if not errors else "error",
        "version": __version__,
        "state_dir": str(state),
        "skills": skill_reports,
        "global": global_report,
        "errors": errors,
    }


def _build_migrated_sync_config(
    *,
    saved: dict[str, Any],
    host_homes: dict[str, Path],
    legacy_stores: dict[str, dict[str, Any]],
    global_plan: dict[str, Any] | None,
    allow_source_rebind: bool = False,
) -> dict[str, Any] | None:
    if not saved and not legacy_stores and global_plan is None:
        return None
    next_doc: dict[str, Any] = dict(saved)
    next_doc["contract_version"] = SYNC_CONTRACT

    targets: dict[str, str] = {}
    if isinstance(saved.get("targets"), dict):
        for k, v in saved["targets"].items():
            if k in HOST_ENV and isinstance(v, str):
                targets[k] = str(logical_absolute(v))
    for k, home in host_homes.items():
        if k in legacy_stores and k not in targets:
            targets[k] = str(home)
    if global_plan and "codex" not in targets:
        targets["codex"] = str(codex_home())
    if targets:
        next_doc["targets"] = targets

    bindings: dict[str, Any] = dict(saved["bindings"]) if isinstance(saved.get("bindings"), dict) else {}
    for host_name, info in legacy_stores.items():
        gb = info.get("global_binding")
        if isinstance(gb, dict) and host_name not in bindings:
            bindings[host_name] = gb

    now_iso = _now()
    if global_plan:
        src_sha = str(global_plan["source_file_sha256"])
        src_commit = str(global_plan["source_commit"])
        src_root = str(global_plan["source_root"])
        next_doc["editable_source_root"] = src_root
        if allow_source_rebind or "source_root" not in next_doc:
            next_doc["source_root"] = src_root
        next_doc["source_commit"] = src_commit
        next_doc["source_file_sha256"] = src_sha
        if allow_source_rebind:
            if global_plan.get("source_identity"):
                next_doc["source_identity"] = global_plan["source_identity"]
            else:
                next_doc.pop("source_identity", None)
        elif global_plan.get("source_identity"):
            next_doc.setdefault("source_identity", global_plan["source_identity"])
        if "codex" in targets and (global_plan["materialize"] or allow_source_rebind or "codex" not in bindings):
            bindings["codex"] = {
                "source_root": src_root,
                "source_commit": src_commit,
                "source_file_sha256": src_sha,
                "target_file_sha256": src_sha,
                "updated_at": now_iso,
            }
        if allow_source_rebind:
            for host_name in list(bindings):
                prev_b = bindings[host_name]
                if isinstance(prev_b, dict):
                    bindings[host_name] = {
                        **prev_b,
                        "source_root": src_root,
                        "source_commit": src_commit,
                        "source_file_sha256": src_sha,
                        "updated_at": now_iso,
                    }
    elif bindings and "source_file_sha256" not in next_doc:
        sample = next(iter(bindings.values()))
        if isinstance(sample, dict) and sample.get("source_file_sha256"):
            next_doc["source_file_sha256"] = str(sample["source_file_sha256"])
            if sample.get("source_commit"):
                next_doc.setdefault("source_commit", str(sample["source_commit"]))

    if bindings:
        next_doc["bindings"] = bindings
    return next_doc


def _global_materialization_plan(
    *,
    source_root: Path,
    saved: dict[str, Any],
    legacy_stores: dict[str, dict[str, Any]],
    allow_source_rebind: bool = False,
) -> dict[str, Any]:
    source = source_root / "global" / "AGENTS.md"
    if (
        assert_physical_regular_file(
            source,
            allow_missing=True,
            allow_missing_parent=True,
            unsafe_code="global_source_unsafe",
        )
        is None
    ):
        raise CoreError("global_source_missing", "global source must contain global/AGENTS.md", path=str(source))
    source_snapshot = read_document(path=source, target="global_agents")
    target = codex_home() / "AGENTS.md"
    target_snapshot = read_document(path=target, target="global_agents")
    source_commit, source_clean = _git_identity(source_root)
    if source_commit is None or not source_clean:
        raise CoreError("global_source_unready", "global source must be a clean Git checkout", source_root=str(source_root))

    origin_identity = _origin_identity(source_root)
    if (
        isinstance(saved.get("source_identity"), str)
        and origin_identity
        and saved["source_identity"] != origin_identity
        and not allow_source_rebind
    ):
        raise CoreError("global_binding_mismatch", "selected global source remote differs from existing sync identity")

    existing_codex_binding: dict[str, Any] | None = None
    if isinstance(saved.get("bindings"), dict) and isinstance(saved["bindings"].get("codex"), dict):
        existing_codex_binding = saved["bindings"]["codex"]
    elif "codex" in legacy_stores and isinstance(legacy_stores["codex"].get("global_binding"), dict):
        existing_codex_binding = legacy_stores["codex"]["global_binding"]

    if existing_codex_binding is not None:
        bound_target_sha = str(existing_codex_binding["target_file_sha256"]).removeprefix("sha256:")
        if target_snapshot.file_sha256 != bound_target_sha:
            raise CoreError(
                "global_instruction_drift",
                "local Codex global target changed after the last binding",
                target=str(target),
            )
    elif target_snapshot.data and target_snapshot.data != source_snapshot.data:
        raise CoreError(
            "global_instruction_drift",
            "non-empty local global target differs from the selected source",
            source=str(source),
            target=str(target),
        )

    return {
        "source_root": str(source_root),
        "source_path": str(source),
        "target_path": str(target),
        "target_existed": target_snapshot.existed,
        "target_before_sha256": target_snapshot.file_sha256,
        "source_commit": source_commit,
        "source_file_sha256": source_snapshot.file_sha256,
        "source_identity": origin_identity,
        "materialize": target_snapshot.data != source_snapshot.data,
    }


def _origin_identity(root: Path) -> str | None:
    try:
        res = run_safe_git(root, "remote", "get-url", "origin", cwd=root, error_code="global_source_unready")
        origin = res.stdout.decode("utf-8", errors="replace").strip()
        if not origin:
            return None
        parsed = urlsplit(origin)
        if parsed.scheme in {"http", "https"} and (parsed.username or parsed.password):
            return None
        return hashlib.sha256(origin.encode("utf-8")).hexdigest()
    except CoreError:
        return None


def _read_hooks() -> tuple[dict[str, Any], bytes | None]:
    path = hooks_path()
    try:
        existed, data = read_physical_regular_bytes(
            path,
            allow_missing_parent=True,
            unsafe_code="hook_config_invalid",
            unsafe_message="Codex hooks.json must be one regular, non-link file",
            unavailable_code="hook_config_invalid",
            unavailable_message="Codex hooks.json is unreadable or invalid",
        )
        if not existed:
            return {}, None
        value = json.loads(data.decode("utf-8"))
    except CoreError:
        raise
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise CoreError("hook_config_invalid", "Codex hooks.json is unreadable or invalid", path=str(path)) from exc
    if not isinstance(value, dict):
        raise CoreError("hook_config_invalid", "Codex hooks.json must contain a JSON object")
    return value, data


def _write_hooks(data: bytes) -> None:
    path = hooks_path()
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


def _prune_dir_if_empty(directory: Path) -> None:
    try:
        if directory.is_dir() and not directory.is_symlink():
            directory.rmdir()
    except OSError:
        pass


def _git_identity(root: Path) -> tuple[str | None, bool]:
    try:
        assert_physical_directory(root)
        commit = run_safe_git(root, "rev-parse", "HEAD", cwd=root, error_code="global_source_unready")
        status = run_safe_git(root, "status", "--porcelain", cwd=root, error_code="global_source_unready")
    except CoreError:
        return None, False
    value = commit.stdout.decode("utf-8", errors="replace").strip()
    return (value or None), not status.stdout.decode("utf-8", errors="replace").strip()


def _package_git_metadata(root: Path) -> tuple[str | None, bool, str | None]:
    if not (root / ".git").exists():
        return None, False, None
    commit, clean = _git_identity(root)
    if not commit:
        return None, False, None
    tag: str | None = None
    try:
        raw_tags = run_safe_git(root, "tag", "--points-at", commit, cwd=root, error_code="global_source_unready")
        tags = sorted(t.strip() for t in raw_tags.stdout.decode("utf-8", errors="replace").splitlines() if t.strip())
        expected = f"v{__version__}"
        tag = expected if expected in tags else (tags[-1] if tags else None)
    except CoreError:
        tag = None
    return commit, clean, tag


def _package_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()
