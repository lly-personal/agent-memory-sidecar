"""Zero-clone four-host global instruction synchronization with 3-state hash drift protection."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
from typing import Any

from agent_memory_sidecar.errors import CoreError
from agent_memory_sidecar.fs_safe import (
    STATE_FILE_NAME,
    atomic_write_bytes,
    atomic_write_json,
    default_codex_home,
    default_pi_agent_dir,
    default_state_dir,
    ensure_safe_file_target,
    exclusive_lock,
    logical_abs,
    read_json_file,
    rollback_files,
    sha256_bytes,
    sha256_file,
    snapshot_files,
)

CONTRACT_VERSION = "global_instruction_sync_v2"
RULES_START_MARKER = "<!-- agent-memory:confirmed-rules:start -->"
RULES_END_MARKER = "<!-- agent-memory:confirmed-rules:end -->"
ANTIGRAVITY_FILE_MAX_BYTES = 24_000
ANTIGRAVITY_RULE_HEADER = "---\ntrigger: always_on\n---\n\n"
ANTIGRAVITY_EMPTY_RULES_BODY = "<!-- No confirmed collaboration rules yet -->\n"
ANTIGRAVITY_CHARTER_REL = Path("config") / "rules" / "01-global-charter.md"
ANTIGRAVITY_RULES_REL = Path("config") / "rules" / "02-confirmed-rules.md"
ANTIGRAVITY_FILES = (
    "config/rules/01-global-charter.md",
    "config/rules/02-confirmed-rules.md",
)
GLOBAL_SOURCE_REL = "global/AGENTS.md"
HOSTS = ("codex", "pi", "claude", "antigravity")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _run_git(args: list[str], *, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            ["git", *args],
            cwd=str(cwd) if cwd else None,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise CoreError("git_failed", f"Git command failed: {' '.join(args)} ({exc})") from exc


def _run_git_bytes(args: list[str], *, cwd: Path | None = None) -> bytes:
    try:
        res = subprocess.run(
            ["git", *args],
            cwd=str(cwd) if cwd else None,
            capture_output=True,
            timeout=60,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise CoreError("git_failed", f"Git command failed: {' '.join(args)} ({exc})") from exc
    if res.returncode != 0:
        err = res.stderr.decode("utf-8", errors="replace").strip()
        raise CoreError("source_read_failed", f"Failed to read {GLOBAL_SOURCE_REL} via git: {err}")
    return res.stdout


def split_antigravity_rules(raw: bytes) -> tuple[bytes, bytes]:
    """Deterministically split global/AGENTS.md into <=24 KB Antigravity always_on shards."""
    text = raw.decode("utf-8").replace("\r\n", "\n")
    idx = text.find(RULES_START_MARKER)
    if idx != -1:
        head = text[:idx].rstrip("\n")
        tail = text[idx:].lstrip("\n")
        part1_body = (head + "\n") if head else ""
        part2_body = tail if (not tail or tail.endswith("\n")) else (tail + "\n")
    else:
        part1_body = text if text.endswith("\n") else (text + "\n")
        part2_body = ANTIGRAVITY_EMPTY_RULES_BODY
    c_bytes = (ANTIGRAVITY_RULE_HEADER + part1_body).encode("utf-8")
    r_bytes = (ANTIGRAVITY_RULE_HEADER + part2_body).encode("utf-8")
    if len(c_bytes) > ANTIGRAVITY_FILE_MAX_BYTES:
        raise CoreError(
            "antigravity_rule_size_exceeded",
            f"01-global-charter.md is {len(c_bytes)} B (limit {ANTIGRAVITY_FILE_MAX_BYTES} B).",
            {"file": ANTIGRAVITY_FILES[0], "bytes": len(c_bytes), "limit": ANTIGRAVITY_FILE_MAX_BYTES},
        )
    if len(r_bytes) > ANTIGRAVITY_FILE_MAX_BYTES:
        raise CoreError(
            "antigravity_rule_size_exceeded",
            f"02-confirmed-rules.md is {len(r_bytes)} B (limit {ANTIGRAVITY_FILE_MAX_BYTES} B).",
            {"file": ANTIGRAVITY_FILES[1], "bytes": len(r_bytes), "limit": ANTIGRAVITY_FILE_MAX_BYTES},
        )
    return c_bytes, r_bytes


def antigravity_combined_sha256(charter: bytes | None, rules: bytes | None) -> str:
    payload = json.dumps(
        {
            ANTIGRAVITY_FILES[0]: sha256_bytes(charter) if charter is not None else None,
            ANTIGRAVITY_FILES[1]: sha256_bytes(rules) if rules is not None else None,
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return sha256_bytes(payload)


def check_host_override_shadow(host: str, target_root: Path) -> None:
    if host in ("codex", "pi"):
        override = target_root / "AGENTS.override.md"
        if override.is_file() and override.stat().st_size > 0:
            raise CoreError(
                "instruction_target_shadowed",
                f"Non-empty {override} shadows {host} global AGENTS.md. Resolve override first.",
                {"host": host, "override": str(override)},
            )


def host_target_paths(host: str, target_root: Path) -> list[Path]:
    if host in ("codex", "pi"):
        return [target_root / "AGENTS.md"]
    if host == "claude":
        return [target_root / "CLAUDE.md"]
    if host == "antigravity":
        return [target_root / ANTIGRAVITY_CHARTER_REL, target_root / ANTIGRAVITY_RULES_REL]
    raise CoreError("invalid_request", f"Unknown host: {host}")


def render_host_payloads(host: str, source_bytes: bytes) -> tuple[list[bytes], str]:
    if host in ("codex", "pi", "claude"):
        return [source_bytes], sha256_bytes(source_bytes)
    if host == "antigravity":
        c_bytes, r_bytes = split_antigravity_rules(source_bytes)
        return [c_bytes, r_bytes], antigravity_combined_sha256(c_bytes, r_bytes)
    raise CoreError("invalid_request", f"Unknown host: {host}")


def read_host_current_sha256(host: str, target_root: Path) -> str | None:
    paths = host_target_paths(host, target_root)
    # Check symlink/reparse safety BEFORE checking .exists(), so broken symlinks fail closed immediately.
    for p in paths:
        ensure_safe_file_target(p, boundary=target_root)
    if host == "antigravity":
        c_path, r_path = paths
        c_raw = c_path.read_bytes() if c_path.exists() else None
        r_raw = r_path.read_bytes() if r_path.exists() else None
        if c_raw is None and r_raw is None:
            return None
        return antigravity_combined_sha256(c_raw, r_raw)
    target = paths[0]
    if not target.exists():
        return None
    return sha256_file(target)


def write_host_projection(host: str, target_root: Path, source_bytes: bytes) -> str:
    payloads, digest = render_host_payloads(host, source_bytes)
    for path, content in zip(host_target_paths(host, target_root), payloads, strict=True):
        atomic_write_bytes(path, content, boundary=target_root)
    return digest


def load_sync_state(state_dir: Path) -> dict[str, Any]:
    state_path = state_dir / STATE_FILE_NAME
    data = read_json_file(state_path)
    if data is None:
        return {
            "contract_version": CONTRACT_VERSION,
            "editable_source_root": None,
            "source_url": None,
            "source_commit": None,
            "source_file_sha256": None,
            "targets": {},
            "bindings": {},
        }
    data.setdefault("contract_version", CONTRACT_VERSION)
    data.setdefault("targets", {})
    data.setdefault("bindings", {})
    return data


def _source_identity(label: str) -> str:
    return hashlib.sha256(label.encode("utf-8")).hexdigest()


def _resolve_source_bytes(
    state: dict[str, Any],
    state_dir: Path,
    *,
    source: str | None = None,
    from_local: bool = False,
) -> dict[str, Any]:
    """Read global/AGENTS.md cleanly via local checkout or zero-clone git fetch/show."""
    candidate = source or state.get("editable_source_root") or state.get("source_url") or state.get("source_root")
    if not candidate:
        raise CoreError(
            "global_binding_missing",
            "No global rules source configured. Pass --source <repo-path-or-url> or run `agent-memory setup --apply --global-rules-source <dir>`.",
        )

    is_url = "://" in candidate or candidate.startswith("git@")
    if is_url:
        cache_dir = state_dir / "origin-cache.git"
        if not cache_dir.exists():
            res = _run_git(["init", "--bare", str(cache_dir)])
            if res.returncode != 0:
                raise CoreError("git_failed", f"Failed to init bare cache: {res.stderr.strip()}")
        fetch = _run_git(["-C", str(cache_dir), "fetch", "--depth", "1", candidate, "HEAD"])
        if fetch.returncode != 0:
            raise CoreError("source_fetch_failed", f"Failed to fetch {candidate}: {fetch.stderr.strip()}")
        commit = _run_git(["-C", str(cache_dir), "rev-parse", "FETCH_HEAD"]).stdout.strip().lower()
        raw = _run_git_bytes(["-C", str(cache_dir), "show", f"{commit}:{GLOBAL_SOURCE_REL}"])
        return {
            "bytes": raw,
            "sha256": sha256_bytes(raw),
            "commit": commit,
            "editable_source_root": state.get("editable_source_root"),
            "source_url": candidate,
            "source_identity": _source_identity(candidate),
        }

    repo = Path(candidate).expanduser().resolve()
    file_path = repo / GLOBAL_SOURCE_REL
    if not file_path.is_file():
        raise CoreError("source_not_found", f"Missing {GLOBAL_SOURCE_REL} under {repo}")
    ensure_safe_file_target(file_path, boundary=repo)

    # Check whether repo is a Git repository.
    in_git = _run_git(["-C", str(repo), "rev-parse", "--is-inside-work-tree"])
    if in_git.returncode != 0:
        raw = file_path.read_bytes()
        return {
            "bytes": raw,
            "sha256": sha256_bytes(raw),
            "commit": None,
            "editable_source_root": str(repo),
            "source_url": state.get("source_url"),
            "source_identity": _source_identity(str(repo)),
        }

    status = _run_git(["-C", str(repo), "status", "--porcelain", "--", GLOBAL_SOURCE_REL])
    if status.returncode == 0 and status.stdout.strip() and not from_local:
        raise CoreError(
            "instruction_source_dirty",
            f"{file_path} has uncommitted edits. Commit/push first or pass --from-local to project working-tree edits.",
        )

    head_res = _run_git(["-C", str(repo), "rev-parse", "HEAD"])
    head_commit = head_res.stdout.strip().lower() if head_res.returncode == 0 else None
    remote_res = _run_git(["-C", str(repo), "remote", "get-url", "origin"])
    remote_url = remote_res.stdout.strip() if remote_res.returncode == 0 else None

    if not from_local and remote_url:
        fetch = _run_git(["-C", str(repo), "fetch", "origin", "main"])
        if fetch.returncode != 0:
            raise CoreError(
                "source_fetch_failed",
                f"Failed to fetch origin/main for {repo}: {fetch.stderr.strip()}. Refusing to project stale cached origin/main; pass --from-local to project local HEAD.",
            )
        origin_res = _run_git(["-C", str(repo), "rev-parse", "--verify", "origin/main"])
        origin_commit = origin_res.stdout.strip().lower() if origin_res.returncode == 0 else None
        if not origin_commit:
            raise CoreError("source_fetch_failed", f"Could not resolve origin/main for {repo}.")
        if head_commit and origin_commit != head_commit:
            ahead = _run_git(["-C", str(repo), "log", "--oneline", f"{origin_commit}..{head_commit}", "--", GLOBAL_SOURCE_REL])
            if ahead.returncode == 0 and ahead.stdout.strip():
                raise CoreError(
                    "instruction_source_unpublished",
                    f"Local {repo} has unpushed commits to {GLOBAL_SOURCE_REL}. Push first or pass --from-local.",
                )
        raw = _run_git_bytes(["-C", str(repo), "show", f"{origin_commit}:{GLOBAL_SOURCE_REL}"])
        return {
            "bytes": raw,
            "sha256": sha256_bytes(raw),
            "commit": origin_commit,
            "editable_source_root": str(repo),
            "source_url": remote_url,
            "source_identity": _source_identity(remote_url),
        }

    raw = file_path.read_bytes() if from_local else (
        _run_git_bytes(["-C", str(repo), "show", f"{head_commit}:{GLOBAL_SOURCE_REL}"]) if head_commit else file_path.read_bytes()
    )
    return {
        "bytes": raw,
        "sha256": sha256_bytes(raw),
        "commit": head_commit,
        "editable_source_root": str(repo),
        "source_url": remote_url or state.get("source_url"),
        "source_identity": _source_identity(remote_url or str(repo)),
    }


def _parse_adopt_map(items: list[str] | None) -> dict[str, str]:
    adopted: dict[str, str] = {}
    for raw in items or []:
        if "=" not in raw:
            raise CoreError("invalid_request", f"Expected HOST=SHA256 for --adopt-existing, got: {raw}")
        host, digest = raw.split("=", 1)
        host = host.strip().lower()
        if host not in HOSTS:
            raise CoreError("invalid_request", f"Unknown host in --adopt-existing: {host}")
        adopted[host] = digest.strip().lower()
    return adopted


def _compute_sync_plan_hash(source_sha: str, actions: dict[str, dict[str, Any]]) -> str:
    compact = {
        h: {
            "action": a["action"],
            "target_root": a.get("target_root"),
            "target_sha": a["target_sha256"],
            "desired_sha": a["desired_sha256"],
        }
        for h, a in sorted(actions.items())
    }
    raw = json.dumps({"source_sha256": source_sha, "actions": compact}, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return sha256_bytes(raw)


def sync_instructions(
    *,
    apply: bool = False,
    plan_hash: str | None = None,
    source: str | None = None,
    from_local: bool = False,
    codex_home: Path | None = None,
    pi_agent_dir: Path | None = None,
    claude_home: Path | None = None,
    antigravity_home: Path | None = None,
    state_dir: Path | None = None,
    adopt_existing: list[str] | None = None,
    unenroll_claude: bool = False,
    unenroll_antigravity: bool = False,
) -> dict[str, Any]:
    s_dir = default_state_dir(state_dir)
    adopted = _parse_adopt_map(adopt_existing)

    def _plan_and_maybe_apply() -> dict[str, Any]:
        state = load_sync_state(s_dir)
        stored_targets: dict[str, str] = dict(state.get("targets") or {})
        bindings: dict[str, dict[str, Any]] = dict(state.get("bindings") or {})

        unenroll_hosts: set[str] = set()
        if unenroll_claude:
            unenroll_hosts.add("claude")
        if unenroll_antigravity:
            unenroll_hosts.add("antigravity")

        # Resolve active targets as normalized logical absolute paths.
        # Unenroll operations ONLY operate on the explicitly unenrolled host(s) and never fetch/mutate Codex/Pi.
        active_targets: dict[str, Path] = {}
        if unenroll_hosts:
            explicit_overrides = {"claude": claude_home, "antigravity": antigravity_home}
            for host in sorted(unenroll_hosts):
                stored = logical_abs(stored_targets[host]) if host in stored_targets else None
                given = logical_abs(explicit_overrides[host]) if explicit_overrides[host] is not None else None
                if stored is not None and given is not None and stored != given:
                    raise CoreError(
                        "invalid_request",
                        f"Cannot unenroll {host} at {given}: enrolled target is {stored}.",
                    )
                chosen = stored or given
                if chosen is not None:
                    active_targets[host] = chosen
            src_info = None
        else:
            active_targets = {
                "codex": logical_abs(default_codex_home(codex_home or (Path(stored_targets["codex"]) if "codex" in stored_targets else None))),
                "pi": logical_abs(default_pi_agent_dir(pi_agent_dir or (Path(stored_targets["pi"]) if "pi" in stored_targets else None))),
            }
            if claude_home is not None:
                active_targets["claude"] = logical_abs(claude_home)
            elif "claude" in stored_targets:
                active_targets["claude"] = logical_abs(stored_targets["claude"])

            if antigravity_home is not None:
                active_targets["antigravity"] = logical_abs(antigravity_home)
            elif "antigravity" in stored_targets:
                active_targets["antigravity"] = logical_abs(stored_targets["antigravity"])
            src_info = _resolve_source_bytes(state, s_dir, source=source, from_local=from_local)

        actions: dict[str, dict[str, Any]] = {}
        conflicts: list[str] = []

        for host in HOSTS:
            if host in unenroll_hosts:
                target_root = active_targets.get(host)
                if target_root is None:
                    actions[host] = {"action": "noop", "enrolled": False, "target_root": None, "target_sha256": None, "desired_sha256": None}
                    continue
                cur_sha = read_host_current_sha256(host, target_root)
                last_sha = (bindings.get(host) or {}).get("target_file_sha256") if host in stored_targets else None
                # Never delete an existing file unless ownership matches enrolled binding or explicit --adopt-existing.
                if cur_sha is not None and (last_sha is None or cur_sha != last_sha) and adopted.get(host) != cur_sha:
                    conflicts.append(host)
                    actions[host] = {
                        "action": "conflict", "enrolled": host in stored_targets, "target_root": str(target_root),
                        "target_sha256": cur_sha, "desired_sha256": None, "expected_sha256": last_sha,
                    }
                else:
                    actions[host] = {
                        "action": "unenroll", "enrolled": False, "target_root": str(target_root),
                        "target_sha256": cur_sha, "desired_sha256": None,
                    }
                continue

            if host not in active_targets:
                continue
            assert src_info is not None
            target_root = active_targets[host]
            check_host_override_shadow(host, target_root)
            _, desired_sha = render_host_payloads(host, src_info["bytes"])
            cur_sha = read_host_current_sha256(host, target_root)
            last_sha = (bindings.get(host) or {}).get("target_file_sha256")

            if cur_sha == desired_sha:
                act = "noop"
            elif cur_sha is None:
                act = "create"
            elif (last_sha is not None and cur_sha == last_sha) or adopted.get(host) == cur_sha:
                act = "update"
            else:
                act = "conflict"
                conflicts.append(host)

            actions[host] = {
                "action": act,
                "enrolled": True,
                "target_root": str(target_root),
                "paths": [str(p) for p in host_target_paths(host, target_root)],
                "target_sha256": cur_sha,
                "desired_sha256": desired_sha,
                "last_applied_sha256": last_sha,
            }

        source_sha = src_info["sha256"] if src_info else (state.get("source_file_sha256") or "")
        computed_hash = _compute_sync_plan_hash(source_sha, actions)

        if conflicts:
            hints = ", ".join(f"{h}={actions[h]['target_sha256']}" for h in conflicts)
            raise CoreError(
                "host_target_drift",
                f"Refusing to overwrite manually modified host target(s): {', '.join(conflicts)}. Pass --adopt-existing {hints} to adopt.",
                {"conflicts": conflicts, "actions": actions},
            )

        if apply:
            if plan_hash is not None and plan_hash.strip().lower() != computed_hash:
                raise CoreError("stale_plan", "Provided --plan-hash does not match current locked sync plan.", {"expected": computed_hash})

            now = _now_iso()
            new_targets = dict(stored_targets)
            new_bindings = dict(bindings)
            affected_paths: list[Path] = []
            for host, info in actions.items():
                if info["action"] in ("unenroll", "create", "update"):
                    affected_paths.extend(host_target_paths(host, active_targets[host]))
            snaps = snapshot_files(affected_paths)
            try:
                for host, info in actions.items():
                    if info["action"] == "unenroll":
                        target_root = active_targets[host]
                        for p in host_target_paths(host, target_root):
                            if p.exists():
                                ensure_safe_file_target(p, boundary=target_root)
                                p.unlink()
                        new_targets.pop(host, None)
                        new_bindings.pop(host, None)
                    elif info["action"] in ("create", "update", "noop") and info.get("enrolled"):
                        target_root = active_targets[host]
                        new_targets[host] = str(target_root)
                        if info["action"] in ("create", "update"):
                            assert src_info is not None
                            written_sha = write_host_projection(host, target_root, src_info["bytes"])
                        else:
                            written_sha = info["desired_sha256"]
                        new_bindings[host] = {
                            "source_commit": src_info["commit"] if src_info else None,
                            "source_file_sha256": source_sha,
                            "target_file_sha256": written_sha,
                            "updated_at": now,
                        }

                updated_state = {
                    "contract_version": CONTRACT_VERSION,
                    "editable_source_root": src_info["editable_source_root"] if src_info else state.get("editable_source_root"),
                    "source_url": src_info["source_url"] if src_info else state.get("source_url"),
                    "source_identity": src_info["source_identity"] if src_info else state.get("source_identity"),
                    "source_commit": src_info["commit"] if src_info else state.get("source_commit"),
                    "source_file_sha256": source_sha or None,
                    "targets": new_targets,
                    "bindings": new_bindings,
                }
                atomic_write_json(s_dir / STATE_FILE_NAME, updated_state)
            except Exception as exc:
                rollback_files(snaps, cause=exc)
                raise

        return {
            "mode": "apply" if apply else "dry_run",
            "plan_hash": computed_hash,
            "source_commit": src_info["commit"] if src_info else state.get("source_commit"),
            "source_file_sha256": source_sha or None,
            "editable_source_root": src_info["editable_source_root"] if src_info else state.get("editable_source_root"),
            "hosts": actions,
            "changed": any(a["action"] in ("create", "update", "unenroll") for a in actions.values()),
        }

    if apply:
        with exclusive_lock(s_dir):
            return _plan_and_maybe_apply()
    return _plan_and_maybe_apply()
