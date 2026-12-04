"""On-demand whole-document four-host distribution and unified JSON binding state (v3.0)."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import shutil
import stat
import tempfile
import uuid
from contextlib import ExitStack
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from .errors import CoreError
from .file_security import (
    assert_physical_regular_file,
    hold_physical_directory,
    logical_absolute,
    prepare_store_parent,
    remove_readonly_tree,
    run_safe_git,
    secure_store_location,
    win_long_path,
)
from .instruction_document import MANAGED_BLOCK_START
from .instructions import (
    InstructionRepository,
    assert_physical_directory,
    atomic_write,
    read_document,
    read_document_bytes,
)
from .legacy_store import read_legacy_global_binding

CONTRACT = "global_instruction_sync_v2"
ACCEPTED_CONTRACTS = frozenset({"global_instruction_sync_v1", "global_instruction_sync_v2"})
OWNER_FILE = "global/AGENTS.md"
HOST_ENV = {
    "codex": "CODEX_HOME",
    "pi": "PI_CODING_AGENT_DIR",
    "claude": "CLAUDE_CONFIG_DIR",
    "antigravity": "GEMINI_HOME",
}
HOST_FILE = {"codex": "AGENTS.md", "pi": "AGENTS.md", "claude": "CLAUDE.md"}
OPT_IN_HOSTS = frozenset({"claude", "antigravity"})
OVERRIDE_HOSTS = frozenset({"codex", "pi"})
ANTIGRAVITY_RULE_MAX_BYTES = 24_000
ANTIGRAVITY_RULE_HEADER = "---\ntrigger: always_on\n---\n\n"
ANTIGRAVITY_EMPTY_RULES_BODY = "<!-- No confirmed collaboration rules yet -->\n"
ANTIGRAVITY_FILES = (
    "config/rules/01-global-charter.md",
    "config/rules/02-confirmed-rules.md",
)
GIT_OBSERVATION_SECONDS = 60


def default_state_dir(state_dir: Path | str | None = None) -> Path:
    if state_dir is not None:
        return logical_absolute(state_dir)
    env_state = os.environ.get("AGENT_MEMORY_STATE_DIR")
    if env_state:
        return logical_absolute(env_state)
    return logical_absolute(Path.home() / ".agents" / "agent-memory")


def _project_antigravity_rules(data: bytes) -> dict[str, bytes]:
    """Deterministically split global AGENTS.md into <=24,000 B Antigravity always_on rules."""
    text = data.decode("utf-8")
    idx = text.find(MANAGED_BLOCK_START)
    if idx != -1:
        head = text[:idx].rstrip("\n")
        tail = text[idx:].lstrip("\n")
        part1_body = (head + "\n") if head else ""
        part2_body = tail if (not tail or tail.endswith("\n")) else (tail + "\n")
    else:
        part1_body = text if text.endswith("\n") else (text + "\n")
        part2_body = ANTIGRAVITY_EMPTY_RULES_BODY
    files = {
        ANTIGRAVITY_FILES[0]: (ANTIGRAVITY_RULE_HEADER + part1_body).encode("utf-8"),
        ANTIGRAVITY_FILES[1]: (ANTIGRAVITY_RULE_HEADER + part2_body).encode("utf-8"),
    }
    for rel, raw in files.items():
        if len(raw) > ANTIGRAVITY_RULE_MAX_BYTES:
            raise CoreError(
                "antigravity_rule_size_exceeded",
                "Antigravity rule projection exceeds the 24,000-byte per-file limit",
                host="antigravity",
                rule_file=rel,
                actual_bytes=len(raw),
                max_bytes=ANTIGRAVITY_RULE_MAX_BYTES,
            )
    return files


def _host_relpaths(name: str) -> tuple[str, ...]:
    return ANTIGRAVITY_FILES if name == "antigravity" else (HOST_FILE[name],)


def _desired_files(name: str, data: bytes) -> dict[str, bytes]:
    if name == "antigravity":
        return _project_antigravity_rules(data)
    return {HOST_FILE[name]: data}


def _assert_host_subdirs(home: Path, name: str) -> None:
    assert_physical_directory(home, allow_missing=True)
    if name == "antigravity":
        assert_physical_directory(home / "config", allow_missing=True)
        assert_physical_directory(home / "config" / "rules", allow_missing=True)


def _read_host_files(home: Path, name: str) -> dict[str, bytes | None]:
    _assert_host_subdirs(home, name)
    return {rel: _bytes(home / rel) for rel in _host_relpaths(name)}


def _host_state_hash(name: str, files: dict[str, bytes | None]) -> str | None:
    if all(raw is None for raw in files.values()):
        return None
    if name != "antigravity":
        raw = files[HOST_FILE[name]]
        return _hash(raw) if raw is not None else None
    manifest = {rel: (_hash(raw) if raw is not None else None) for rel, raw in sorted(files.items())}
    return _hash(_json(manifest))


def _host_has_content(files: dict[str, bytes | None]) -> bool:
    return any(raw for raw in files.values())


def _host_matches(current: dict[str, bytes | None], desired: dict[str, bytes]) -> bool:
    return all(current.get(rel) == raw for rel, raw in desired.items())


def _encode_recovery_before(name: str, current: dict[str, bytes | None]) -> Any:
    if name != "antigravity":
        raw = current[HOST_FILE[name]]
        return base64.b64encode(raw).decode() if raw is not None else None
    return {
        rel: (base64.b64encode(raw).decode() if raw is not None else None)
        for rel, raw in sorted(current.items())
    }


def _hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _json(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _git(root: Path, *args: str) -> bytes:
    return run_safe_git(
        root,
        *args,
        cwd=root,
        timeout=GIT_OBSERVATION_SECONDS,
        error_code="instruction_source_unavailable",
        error_message="Git source operation failed",
    ).stdout


def _origin(root: Path) -> str:
    origin = _git(root, "remote", "get-url", "origin").decode().strip()
    parsed = urlsplit(origin)
    if parsed.scheme in {"http", "https"} and (parsed.username or parsed.password or parsed.query or parsed.fragment):
        raise CoreError("instruction_source_credentials", "Use Git credentials, not credentials embedded in a remote")
    return origin


def _clean(root: Path) -> None:
    assert_physical_directory(root)
    if _git(root, "status", "--porcelain"):
        raise CoreError("instruction_source_dirty", "Publish or reconcile the source worktree before synchronizing")


def _bytes(path: Path, *, directory_fd: int | None = None) -> bytes | None:
    snapshot = read_document(path=path, target="global_agents", directory_fd=directory_fd)
    return snapshot.data if snapshot.existed else None


def _record(path: Path, *, directory_fd: int | None = None) -> dict[str, Any] | None:
    data = _bytes(path, directory_fd=directory_fd)
    if data is None:
        return None
    try:
        value = json.loads(data)
        if not isinstance(value, dict):
            raise ValueError("object required")
        return value
    except (ValueError, UnicodeError) as exc:
        raise CoreError("instruction_sync_state_invalid", "Local synchronization metadata is invalid") from exc


def _legacy_store(home: Path) -> Path:
    return home / "agent-memory-sidecar" / "memory.sqlite"


def _normalize_binding_dict(raw: Any) -> dict[str, Any] | None:
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise CoreError("instruction_sync_state_invalid", "Host binding entry must be an object")
    required = ("source_root", "source_commit", "source_file_sha256", "target_file_sha256", "updated_at")
    if not all(isinstance(raw.get(k), str) and raw[k] for k in required):
        raise CoreError("instruction_sync_state_invalid", "Host binding entry is incomplete")
    return {
        "source_root": str(raw["source_root"]),
        "source_commit": str(raw["source_commit"]),
        "source_file_sha256": str(raw["source_file_sha256"]).removeprefix("sha256:"),
        "target_file_sha256": str(raw["target_file_sha256"]).removeprefix("sha256:"),
        "updated_at": str(raw["updated_at"]),
    }


def _binding(home: Path, saved: dict[str, Any] | None = None, host: str | None = None) -> dict[str, Any] | None:
    if saved and host and isinstance(saved.get("bindings"), dict):
        if host in saved["bindings"]:
            return _normalize_binding_dict(saved["bindings"][host])
    return read_legacy_global_binding(
        _legacy_store(home),
        error_code="instruction_binding_unavailable",
    )


def _is_managed_snapshot(path: Path, state: Path) -> bool:
    sources_root = logical_absolute(state / "sources")
    candidate = logical_absolute(path)
    try:
        candidate.relative_to(sources_root)
        return True
    except ValueError:
        return False


def _distinct_hosts(targets: dict[str, Path]) -> None:
    identities = set()
    for path in targets.values():
        assert_physical_directory(path, allow_missing=True)
        if path.exists():
            value = path.stat()
            identity = (value.st_dev, value.st_ino)
        else:
            identity = os.path.normcase(str(path.resolve()))
        if identity in identities:
            raise CoreError("instruction_target_alias", "Hosts must have distinct physical instruction directories")
        identities.add(identity)


def _targets(
    codex_home: Path | None,
    pi_agent_dir: Path | None,
    claude_home: Path | None,
    antigravity_home: Path | None,
    saved: dict[str, Any],
) -> dict[str, Path]:
    explicit = {
        name: path
        for name, path in {
            "codex": codex_home,
            "pi": pi_agent_dir,
            "claude": claude_home,
            "antigravity": antigravity_home,
        }.items()
        if path is not None
    }
    raw_targets = saved.get("targets", {})
    if not isinstance(raw_targets, dict):
        raise CoreError("instruction_sync_state_invalid", "Saved targets must be a JSON object")
    targets = {name: logical_absolute(path) for name, path in raw_targets.items()}
    if set(targets) - set(HOST_ENV):
        raise CoreError("instruction_sync_state_invalid", "Unknown host binding")
    defaults = {"codex": Path.home() / ".codex", "pi": Path.home() / ".pi" / "agent"}
    for name in HOST_ENV:
        if name in OPT_IN_HOSTS and name not in explicit and name not in targets:
            continue
        observed = explicit.get(name)
        configured = os.environ.get(HOST_ENV[name])
        if (
            name in OPT_IN_HOSTS
            and observed is not None
            and configured
            and logical_absolute(observed) != logical_absolute(configured)
        ):
            raise CoreError(
                "instruction_target_rebind_required",
                f"Explicit {name} directory differs from the active host context",
                host=name,
            )
        if observed is None and configured:
            observed = Path(configured)
        if observed is not None:
            observed = logical_absolute(observed)
            if name in targets and targets[name] != observed:
                raise CoreError(
                    "instruction_target_rebind_required",
                    "Existing host directory differs; review the binding before changing it",
                    host=name,
                )
            if name in OPT_IN_HOSTS and name not in targets and not observed.is_dir():
                raise CoreError(
                    "instruction_targets_missing",
                    f"{name} enrollment requires an existing observed host directory",
                    host=name,
                )
            targets[name] = observed
        elif name not in targets and not explicit and name in defaults and defaults[name].is_dir():
            targets[name] = logical_absolute(defaults[name])
    if not targets:
        raise CoreError("instruction_targets_missing", "No enrolled or observed host directory")
    _distinct_hosts(targets)
    return targets


def synchronize(
    *,
    source: Path | None = None,
    codex_home: Path | None = None,
    pi_agent_dir: Path | None = None,
    claude_home: Path | None = None,
    antigravity_home: Path | None = None,
    state_dir: Path | None = None,
    apply: bool = False,
    plan_hash: str | None = None,
    adopt_existing: list[str] | None = None,
) -> dict[str, Any]:
    state = default_state_dir(state_dir)
    assert_physical_directory(state, allow_missing=True)
    journal = state / "instruction-sync-recovery.json"
    if _bytes(journal) is not None:
        raise CoreError(
            "instruction_sync_recovery_required",
            "An interrupted transaction requires reviewed recovery; no targets were overwritten",
        )
    tx_root = state / "transactions"
    if tx_root.is_dir() and any(
        d.is_dir() and not d.name.startswith((".cleanup-tx_", ".staging-tx_"))
        for d in tx_root.iterdir()
    ):
        raise CoreError(
            "pending_transaction_present",
            "An interrupted rule transaction exists in state/transactions; complete recovery before syncing",
            journal=str(tx_root),
        )
    config_path = state / "instruction-sync.json"
    config_before = _bytes(config_path)
    saved = _record(config_path) or {}
    if saved and saved.get("contract_version") not in ACCEPTED_CONTRACTS | {None}:
        raise CoreError("instruction_sync_state_invalid", "Unsupported synchronization metadata version")
    targets = _targets(codex_home, pi_agent_dir, claude_home, antigravity_home, saved)
    bindings = {name: _binding(home, saved, name) for name, home in targets.items()}
    accepted: dict[str, str] = {}
    for selection in adopt_existing or []:
        host, separator, digest = selection.partition("=")
        if (
            separator != "="
            or host not in targets
            or host in accepted
            or bindings[host] is not None
            or len(digest) != 64
            or any(character not in "0123456789abcdef" for character in digest)
        ):
            raise CoreError(
                "instruction_adoption_invalid",
                "First enrollment requires an exact reviewed host/content hash, not a force override",
            )
        accepted[host] = digest

    source_root = source or saved.get("editable_source_root") or saved.get("source_root")
    if source_root is None:
        candidates = {row["source_root"] for row in bindings.values() if row}
        if len(candidates) != 1:
            raise CoreError(
                "instruction_source_binding_missing",
                "First installation requires one explicitly selected canonical source",
            )
        source_root = candidates.pop()
    root = logical_absolute(source_root)
    _clean(root)
    if _git(root, "branch", "--show-current").decode().strip() != "main":
        raise CoreError("instruction_source_branch", "Canonical source must be on main")
    origin = _origin(root)
    source_identity = _hash(origin.encode())
    if saved and saved.get("source_identity") and saved.get("source_identity") != source_identity:
        raise CoreError(
            "instruction_source_rebind_required",
            "Synchronization cannot replace the canonical source identity",
        )

    editable_root: Path | None = None
    if source is not None and not _is_managed_snapshot(logical_absolute(source), state):
        editable_root = logical_absolute(source)
    elif isinstance(saved.get("editable_source_root"), str) and saved["editable_source_root"].strip():
        cand = logical_absolute(saved["editable_source_root"])
        if cand.exists():
            editable_root = cand
    elif not _is_managed_snapshot(root, state):
        editable_root = root

    if editable_root is not None and editable_root != root:
        _clean(editable_root)
        if _git(editable_root, "branch", "--show-current").decode().strip() != "main":
            raise CoreError("instruction_source_branch", "Editable canonical source must be on main")
        if _origin(editable_root) != origin:
            raise CoreError(
                "instruction_source_rebind_required",
                "Editable canonical source belongs to another remote",
            )

    for row in bindings.values():
        if row:
            bound = logical_absolute(row["source_root"])
            if bound.exists():
                _clean(bound)
                if _origin(bound) != origin:
                    raise CoreError(
                        "instruction_source_rebind_required",
                        "Host binding belongs to another canonical source",
                    )

    with tempfile.TemporaryDirectory(prefix="agent-memory-source-") as directory:
        stage = Path(directory) / "source"
        _git(
            Path(directory),
            "-c",
            "core.autocrlf=false",
            "clone",
            "--quiet",
            "--branch",
            "main",
            "--single-branch",
            "--",
            origin,
            str(stage),
        )
        commit = _git(stage, "rev-parse", "HEAD").decode().strip()
        data = _git(stage, "show", f"{commit}:{OWNER_FILE}")
        read_document_bytes(data=data, path=stage / OWNER_FILE, target="global_agents")
        if _bytes(stage / OWNER_FILE) != data:
            raise CoreError("instruction_source_snapshot_drift", "Checkout bytes differ from the committed document")
        if not data:
            raise CoreError("instruction_source_empty", "The published global document is empty")

        for check_root in ({root, editable_root} - {None}):
            assert check_root is not None
            local_commit = _git(check_root, "rev-parse", "HEAD").decode().strip()
            try:
                _git(stage, "merge-base", "--is-ancestor", local_commit, commit)
            except CoreError as exc:
                raise CoreError(
                    "instruction_source_unpublished",
                    "Local source is not an ancestor of published main",
                ) from exc

        digest = _hash(data)
        snapshot_root = state / "sources" / source_identity / commit
        desired_by_host: dict[str, dict[str, bytes]] = {name: _desired_files(name, data) for name in targets}
        before: dict[str, dict[str, bytes | None]] = {}
        rows = []
        for name, home in targets.items():
            if name in OVERRIDE_HOSTS and _bytes(home / "AGENTS.override.md") is not None:
                raise CoreError(
                    "instruction_target_shadowed",
                    "Host override prevents global instruction qualification",
                    host=name,
                )
            current = _read_host_files(home, name)
            desired = desired_by_host[name]
            before[name] = current
            before_hash = _host_state_hash(name, current)
            binding = bindings[name]
            if name in accepted and (before_hash is None or before_hash != accepted[name]):
                raise CoreError("instruction_sync_stale_plan", "Reviewed first-enrollment content changed", host=name)
            if (
                _host_has_content(current)
                and not _host_matches(current, desired)
                and name not in accepted
                and (binding is None or before_hash != binding["target_file_sha256"])
            ):
                raise CoreError(
                    "global_instruction_drift",
                    "Local instructions differ from the last deployment; no target changed",
                    host=name,
                )
            row_entry: dict[str, Any] = {
                "host": name,
                "target": str(home / "config" / "rules") if name == "antigravity" else str(home / HOST_FILE[name]),
                "before_sha256": before_hash,
                "action": "noop" if _host_matches(current, desired) else "update",
                "binding": binding,
            }
            if name == "antigravity":
                row_entry["targets"] = [str(home / rel) for rel in ANTIGRAVITY_FILES]
                row_entry["target_sha256"] = _host_state_hash(name, desired)
            rows.append(row_entry)

        now_iso = datetime.now(UTC).isoformat()
        next_bindings: dict[str, dict[str, str]] = {}
        for name in targets:
            target_hash = _host_state_hash(name, desired_by_host[name])
            assert target_hash is not None
            prev = bindings[name]
            updated_at = (
                prev["updated_at"]
                if (
                    prev is not None
                    and prev.get("source_commit") == commit
                    and prev.get("source_file_sha256") == digest
                    and prev.get("target_file_sha256") == target_hash
                )
                else now_iso
            )
            next_bindings[name] = {
                "source_root": str(snapshot_root),
                "source_commit": commit,
                "source_file_sha256": digest,
                "target_file_sha256": target_hash,
                "updated_at": updated_at,
            }

        desired_config: dict[str, Any] = {
            "contract_version": CONTRACT,
            "source_identity": source_identity,
            "source_root": str(snapshot_root),
            "source_commit": commit,
            "source_file_sha256": digest,
            "targets": {key: str(value) for key, value in targets.items()},
            "bindings": next_bindings,
        }
        if editable_root is not None:
            desired_config["editable_source_root"] = str(editable_root)

        plan = {
            "contract_version": CONTRACT,
            "source_identity": source_identity,
            "source_commit": commit,
            "content_sha256": digest,
            "targets": rows,
            "state_dir": str(state),
            "config_before_sha256": _hash(config_before) if config_before is not None else None,
            "adopt_existing": accepted,
        }
        computed_hash = _hash(_json(plan))
        receipt = {
            "contract_version": CONTRACT,
            "source_commit": commit,
            "content_sha256": digest,
            "plan_hash": computed_hash,
            "applied": False,
            "hosts": [{"host": row["host"], "action": row["action"]} for row in rows],
            "adoption": "unverified",
            "other_devices": "unverified",
        }
        if not apply:
            return {**receipt, "status": "planned"}
        if not plan_hash or plan_hash != computed_hash:
            raise CoreError("instruction_sync_stale_plan", "Preview changed; inspect the fresh plan before applying")

        paths = [
            config_path,
            journal,
            *(home / rel for name, home in targets.items() for rel in _host_relpaths(name)),
            *([editable_root / OWNER_FILE] if editable_root is not None else []),
            *(
                Path(row["source_root"]) / OWNER_FILE
                for row in bindings.values()
                if row and Path(row["source_root"]).exists()
            ),
        ]
        repository = InstructionRepository(state_dir=state)
        with repository.lock_paths(paths):
            fresh_saved = _record(config_path) or {}
            if _bytes(journal) is not None or _bytes(config_path) != config_before:
                raise CoreError("instruction_sync_stale_plan", "Synchronization state changed while waiting for the lock")
            for name, home in targets.items():
                if (
                    _read_host_files(home, name) != before[name]
                    or _binding(home, fresh_saved, name) != bindings[name]
                    or (name in OVERRIDE_HOSTS and _bytes(home / "AGENTS.override.md") is not None)
                ):
                    raise CoreError("instruction_sync_stale_plan", "Host changed while waiting for the lock", host=name)
            if editable_root is not None:
                _clean(editable_root)
            for row in bindings.values():
                if row and Path(row["source_root"]).exists():
                    _clean(Path(row["source_root"]))
            _apply(
                state=state,
                snapshot_root=snapshot_root,
                stage=stage,
                data=data,
                desired_by_host=desired_by_host,
                targets=targets,
                before=before,
                bindings=bindings,
                config=desired_config,
                config_before=config_before,
            )
        return {**receipt, "applied": True, "status": "reload_required"}


def _apply(
    *,
    state: Path,
    snapshot_root: Path,
    stage: Path,
    data: bytes,
    desired_by_host: dict[str, dict[str, bytes]],
    targets: dict[str, Path],
    before: dict[str, dict[str, bytes | None]],
    bindings: dict[str, Any],
    config: dict[str, Any],
    config_before: bytes | None,
) -> None:
    journal = state / "instruction-sync-recovery.json"
    config_path = state / "instruction-sync.json"
    prepare_store_parent(journal)
    secure_store_location(journal, allow_missing=True)
    digest = _hash(data)
    snapshot_created = False
    if snapshot_root.exists():
        _clean(snapshot_root)
        if (
            _bytes(snapshot_root / OWNER_FILE) != data
            or _origin(snapshot_root) != _origin(stage)
            or _git(snapshot_root, "rev-parse", "HEAD").decode().strip() != snapshot_root.name
        ):
            raise CoreError("instruction_source_snapshot_drift", "Managed source snapshot differs from the verified source")
    else:
        prepare_store_parent(snapshot_root / OWNER_FILE)
        (snapshot_root / "global").rmdir()
        snapshot_root.rmdir()
        temp_snapshot = snapshot_root.parent / f".stage-{snapshot_root.name}-{uuid.uuid4().hex}"
        try:
            shutil.copytree(win_long_path(stage), win_long_path(temp_snapshot))
            os.replace(win_long_path(temp_snapshot), win_long_path(snapshot_root))
        except BaseException:
            remove_readonly_tree(temp_snapshot)
            raise
        snapshot_created = True

    recovery = {
        "contract_version": CONTRACT,
        "targets": {
            name: {
                "home": str(home),
                "before": _encode_recovery_before(name, before[name]),
                "binding": bindings[name],
            }
            for name, home in targets.items()
        },
        "config_before": base64.b64encode(config_before).decode() if config_before is not None else None,
        "after_sha256": digest,
    }
    atomic_write(journal, _json(recovery))
    touched: list[str] = []
    written_files: dict[str, list[str]] = {}
    config_written = False
    desired_config_bytes = _json(config)
    saved_before = json.loads(config_before.decode("utf-8")) if config_before is not None else {}
    try:
        for name, home in targets.items():
            desired = desired_by_host[name]
            if (
                _read_host_files(home, name) != before[name]
                or _binding(home, saved_before, name) != bindings[name]
                or (name in OVERRIDE_HOSTS and _bytes(home / "AGENTS.override.md") is not None)
            ):
                raise CoreError("instruction_sync_stale_plan", "Host changed before its write", host=name)
            touched.append(name)
            written_files[name] = []
            for rel, raw in desired.items():
                target = home / rel
                prepare_store_parent(target)
                if before[name][rel] != raw:
                    written_files[name].append(rel)
                    atomic_write(target, raw)
            if not _host_matches(_read_host_files(home, name), desired):
                raise CoreError("instruction_sync_readback_failed", "Target readback differs", host=name)
        if _bytes(config_path) != desired_config_bytes:
            config_written = True
            atomic_write(config_path, desired_config_bytes)
        if _bytes(config_path) != desired_config_bytes:
            raise CoreError("instruction_sync_readback_failed", "Local source binding readback differs")
    except BaseException as failure:
        errors: list[str] = []
        for name in reversed(touched):
            home = targets[name]
            desired = desired_by_host[name]
            try:
                for rel in written_files.get(name, []):
                    raw = desired[rel]
                    target = home / rel
                    if _bytes(target) not in (before[name][rel], raw):
                        raise CoreError(
                            "instruction_sync_recovery_required",
                            "Concurrent edit retained during rollback",
                            host=name,
                        )
                for rel in reversed(written_files.get(name, [])):
                    target = home / rel
                    if before[name][rel] is None:
                        target.unlink(missing_ok=True)
                    else:
                        atomic_write(target, before[name][rel])
            except Exception:
                errors.append(name)
        try:
            if config_written:
                current_config = _bytes(config_path)
                if current_config not in (config_before, desired_config_bytes):
                    errors.append("source_binding")
                elif config_before is None:
                    config_path.unlink(missing_ok=True)
                else:
                    atomic_write(config_path, config_before)
        except Exception:
            errors.append("source_binding")
        if errors:
            raise CoreError(
                "instruction_sync_recovery_required",
                "Rollback incomplete; preserve recovery data and inspect affected hosts",
                hosts=errors,
            ) from failure
        journal.unlink()
        if snapshot_created:
            remove_readonly_tree(snapshot_root)
        raise
    try:
        journal.unlink()
    except OSError as exc:
        raise CoreError(
            "instruction_sync_cleanup_required",
            "Deployment committed; recovery journal cleanup remains",
            operation_committed=True,
        ) from exc


def _unenroll_host(
    *,
    host: str,
    host_home: Path | None = None,
    state_dir: Path | None = None,
    apply: bool = False,
    plan_hash: str | None = None,
) -> dict[str, Any]:
    """Remove only an exact managed Claude or Antigravity projection."""
    label = "Antigravity" if host == "antigravity" else host.capitalize()
    relpaths = _host_relpaths(host)
    state = default_state_dir(state_dir)
    assert_physical_directory(state, allow_missing=True)
    journal, config_path = state / "instruction-sync-recovery.json", state / "instruction-sync.json"
    if _bytes(journal) is not None:
        raise CoreError("instruction_sync_recovery_required", "An interrupted transaction requires reviewed recovery")
    tx_root = state / "transactions"
    if tx_root.is_dir() and any(
        d.is_dir() and not d.name.startswith((".cleanup-tx_", ".staging-tx_"))
        for d in tx_root.iterdir()
    ):
        raise CoreError(
            "pending_transaction_present",
            "An interrupted rule transaction exists in state/transactions; complete recovery before unenrolling",
            journal=str(tx_root),
        )
    config_before = _bytes(config_path)
    saved = _record(config_path) or {}
    targets = saved.get("targets", {})
    if not isinstance(targets, dict) or set(targets) - set(HOST_ENV):
        raise CoreError("instruction_sync_state_invalid", "Unknown host binding")
    if host not in targets or config_before is None:
        raise CoreError("instruction_host_not_enrolled", f"{label} is not enrolled; no files were removed")
    home = logical_absolute(targets[host])
    _distinct_hosts({name: logical_absolute(path) for name, path in targets.items()})
    for observed in (host_home, os.environ.get(HOST_ENV[host])):
        if observed and logical_absolute(observed) != home:
            raise CoreError(
                "instruction_target_rebind_required",
                f"{label} directory differs from the saved enrollment",
                host=host,
            )
    assert_physical_directory(home)
    before_files = _read_host_files(home, host)
    before_hash = _host_state_hash(host, before_files)
    binding = _binding(home, saved, host)
    expected_roots = {
        logical_absolute(p)
        for p in (saved.get("source_root"), saved.get("editable_source_root"))
        if isinstance(p, str) and p.strip()
    }
    if (
        binding is None
        or not expected_roots
        or (
            logical_absolute(binding["source_root"]) not in expected_roots
            and binding.get("source_file_sha256") != saved.get("source_file_sha256")
        )
        or (host == "claude" and binding["source_file_sha256"] != binding["target_file_sha256"])
    ):
        raise CoreError("instruction_binding_unavailable", f"{label} enrollment and source binding do not match")
    if any(raw is None for raw in before_files.values()) or before_hash != binding["target_file_sha256"]:
        raise CoreError(
            "global_instruction_drift",
            f"{label} instructions differ from their bound deployment; nothing was removed",
            host=host,
        )
    target_paths = {rel: home / rel for rel in relpaths}
    target_stats = {rel: path.lstat() for rel, path in target_paths.items()}
    next_saved = {**saved, "targets": {name: path for name, path in targets.items() if name != host}}
    if isinstance(saved.get("bindings"), dict):
        next_saved["bindings"] = {name: val for name, val in saved["bindings"].items() if name != host}
    config_after = _json(next_saved)
    identity_field = (
        {"target_identity": [target_stats[relpaths[0]].st_dev, target_stats[relpaths[0]].st_ino]}
        if host == "claude"
        else {"target_identities": {rel: [st.st_dev, st.st_ino] for rel, st in sorted(target_stats.items())}}
    )
    plan = {
        "contract_version": "global_instruction_unenroll_v1",
        "host": host,
        "home": str(home),
        "config_before_sha256": _hash(config_before),
        "before_sha256": before_hash,
        "binding": binding,
        **identity_field,
    }
    computed_hash = _hash(_json(plan))
    receipt = {
        "contract_version": plan["contract_version"],
        "host": host,
        "plan_hash": computed_hash,
        "remaining_hosts": sorted(set(targets) - {host}),
        "applied": False,
        "adoption": "unverified",
    }
    if not apply:
        return {**receipt, "status": "planned"}
    if not plan_hash or plan_hash != computed_hash:
        raise CoreError("instruction_sync_stale_plan", "Exit preview changed; inspect a fresh plan before applying")

    def relative(fd: int | None, path: Path) -> str:
        return path.name if fd is not None else str(path)

    def entry(fd: int | None, path: Path):
        try:
            return os.stat(relative(fd, path), dir_fd=fd, follow_symlinks=False)
        except FileNotFoundError:
            return None

    with InstructionRepository(state_dir=state).lock_paths([config_path, journal, *target_paths.values()]):
        fresh_saved = _record(config_path) or {}
        if (
            _bytes(journal) is not None
            or _bytes(config_path) != config_before
            or _read_host_files(home, host) != before_files
            or _binding(home, fresh_saved, host) != binding
        ):
            raise CoreError("instruction_sync_stale_plan", f"{label} enrollment changed while waiting for the lock")
        prepare_store_parent(journal)
        secure_store_location(journal, allow_missing=True)
        with ExitStack() as outer:
            home_fd = outer.enter_context(hold_physical_directory(home))
            src_fd = outer.enter_context(hold_physical_directory(home / "config" / "rules")) if host == "antigravity" else home_fd
            state_fd = outer.enter_context(hold_physical_directory(state))

            def selected_state_exists() -> bool:
                try:
                    return state_fd is None or os.path.samestat(os.fstat(state_fd), state.stat())
                except OSError:
                    return False

            if _bytes(config_path, directory_fd=state_fd) != config_before or _bytes(journal, directory_fd=state_fd) is not None:
                raise CoreError("instruction_sync_stale_plan", "State changed while opening")
            stage = home / (".agent-memory-exit-" + uuid.uuid4().hex)
            os.mkdir(relative(home_fd, stage), mode=0o700, dir_fd=home_fd)
            captured = {
                rel: (stage / "instruction" if host == "claude" else stage / f"rule-{idx}.md")
                for idx, rel in enumerate(relpaths)
            }
            capture_pending = stage_cleanup_started = False
            try:
                for dst in captured.values():
                    secure_store_location(dst, allow_missing=True)
                with ExitStack() as handles:
                    if home_fd is not None:
                        stage_fd = os.open(stage.name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=home_fd)
                        handles.callback(os.close, stage_fd)
                    else:
                        stage_fd = handles.enter_context(hold_physical_directory(stage))
                    recovery = {
                        "contract_version": plan["contract_version"],
                        "targets": {
                            host: {
                                "home": str(home),
                                "before": _encode_recovery_before(host, before_files),
                                "binding": binding,
                                "capture_directory": str(stage),
                            }
                        },
                        "config_before": base64.b64encode(config_before).decode(),
                        "after_sha256": None,
                    }
                    atomic_write(journal, _json(recovery), directory_fd=state_fd)
                    verified: dict[str, bool] = {}
                    config_started = False

                    def approved_capture(rel: str) -> bool:
                        dst = captured[rel]
                        value = entry(stage_fd, dst)
                        expected_bytes = before_files[rel]
                        assert expected_bytes is not None
                        if (
                            value is None
                            or not stat.S_ISREG(value.st_mode)
                            or value.st_nlink != 1
                            or not os.path.samestat(target_stats[rel], value)
                        ):
                            return False
                        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
                        descriptor = os.open(relative(stage_fd, dst), flags, dir_fd=stage_fd)
                        with os.fdopen(descriptor, "rb") as stream:
                            return (
                                os.path.samestat(target_stats[rel], os.fstat(stream.fileno()))
                                and stream.read(len(expected_bytes) + 1) == expected_bytes
                            )

                    try:
                        for rel in relpaths:
                            os.replace(
                                relative(src_fd, target_paths[rel]),
                                relative(stage_fd, captured[rel]),
                                src_dir_fd=src_fd,
                                dst_dir_fd=stage_fd,
                            )
                            capture_pending = True
                            verified[rel] = approved_capture(rel)
                            if not verified[rel]:
                                raise CoreError(
                                    "instruction_sync_recovery_required",
                                    "A changed instruction was captured and retained",
                                    capture_directory=str(stage),
                                )
                        if _bytes(config_path, directory_fd=state_fd) != config_before:
                            raise CoreError("instruction_sync_stale_plan", "Enrollment changed before removal")
                        config_started = True
                        atomic_write(config_path, config_after, directory_fd=state_fd)
                        if (
                            any(entry(src_fd, p) is not None for p in target_paths.values())
                            or _bytes(config_path, directory_fd=state_fd) != config_after
                        ):
                            raise CoreError("instruction_sync_readback_failed", f"{label} exit readback differs")
                        if not selected_state_exists():
                            raise CoreError("instruction_sync_stale_plan", "Selected state directory moved; recovery retained")
                    except BaseException as failure:
                        errors: list[str] = []
                        try:
                            current = _bytes(config_path, directory_fd=state_fd)
                            if config_started and current == config_after:
                                atomic_write(config_path, config_before, directory_fd=state_fd)
                            elif current != config_before:
                                errors.append("source_binding")
                        except Exception:
                            errors.append("source_binding")
                        for rel in reversed(relpaths):
                            err_key = "claude_file" if host == "claude" else rel
                            try:
                                cap = entry(stage_fd, captured[rel])
                                if cap is not None:
                                    if not verified.get(rel) or not approved_capture(rel):
                                        raise CoreError("instruction_sync_recovery_required", "Changed capture retained")
                                    os.link(
                                        relative(stage_fd, captured[rel]),
                                        relative(src_fd, target_paths[rel]),
                                        src_dir_fd=stage_fd,
                                        dst_dir_fd=src_fd,
                                        follow_symlinks=False,
                                    )
                                    os.unlink(relative(stage_fd, captured[rel]), dir_fd=stage_fd)
                                elif entry(src_fd, target_paths[rel]) is None:
                                    errors.append(err_key)
                            except Exception:
                                errors.append(err_key)
                        capture_pending = any(entry(stage_fd, dst) is not None for dst in captured.values())
                        if errors:
                            raise CoreError(
                                "instruction_sync_recovery_required",
                                "Exit recovery material retained",
                                hosts=errors,
                                capture_directory=str(stage),
                            ) from failure
                        if not selected_state_exists():
                            raise CoreError(
                                "instruction_sync_recovery_required",
                                "Selected state directory moved; inspect retained journal",
                            ) from failure
                        try:
                            os.unlink(relative(state_fd, journal), dir_fd=state_fd)
                        except OSError as exc:
                            raise CoreError(
                                "instruction_sync_recovery_required",
                                "Exit rolled back; journal cleanup remains",
                                operation_committed=False,
                            ) from exc
                        raise
                    try:
                        for rel in relpaths:
                            if not approved_capture(rel):
                                raise OSError("instruction capture changed after commit")
                            os.unlink(relative(stage_fd, captured[rel]), dir_fd=stage_fd)
                        capture_pending = False
                    except OSError as exc:
                        raise CoreError(
                            "instruction_sync_cleanup_required",
                            f"{label} exit committed; capture retained",
                            operation_committed=True,
                            capture_directory=str(stage),
                        ) from exc
                stage_cleanup_started = True
                os.rmdir(relative(home_fd, stage), dir_fd=home_fd)
            except BaseException as failure:
                if not capture_pending and not stage_cleanup_started:
                    try:
                        os.rmdir(relative(home_fd, stage), dir_fd=home_fd)
                    except OSError as exc:
                        raise CoreError(
                            "instruction_sync_recovery_required",
                            "Owned stage cleanup remains",
                            capture_directory=str(stage),
                        ) from exc
                if _bytes(config_path, directory_fd=state_fd) == config_after and not isinstance(failure, CoreError):
                    raise CoreError(
                        "instruction_sync_cleanup_required",
                        f"{label} exit committed; stage cleanup remains",
                        operation_committed=True,
                        capture_directory=str(stage),
                    ) from failure
                raise
            try:
                os.unlink(relative(state_fd, journal), dir_fd=state_fd)
            except OSError as exc:
                raise CoreError(
                    "instruction_sync_cleanup_required",
                    f"{label} exit committed; journal cleanup remains",
                    operation_committed=True,
                ) from exc
    return {**receipt, "status": "unenrolled", "applied": True}


def unenroll_claude(
    *,
    claude_home: Path | None = None,
    state_dir: Path | None = None,
    apply: bool = False,
    plan_hash: str | None = None,
) -> dict[str, Any]:
    """Remove only an exact managed Claude projection."""
    return _unenroll_host(host="claude", host_home=claude_home, state_dir=state_dir, apply=apply, plan_hash=plan_hash)


def unenroll_antigravity(
    *,
    antigravity_home: Path | None = None,
    state_dir: Path | None = None,
    apply: bool = False,
    plan_hash: str | None = None,
) -> dict[str, Any]:
    """Remove only an exact managed Antigravity 2-file rule projection."""
    return _unenroll_host(
        host="antigravity",
        host_home=antigravity_home,
        state_dir=state_dir,
        apply=apply,
        plan_hash=plan_hash,
    )
