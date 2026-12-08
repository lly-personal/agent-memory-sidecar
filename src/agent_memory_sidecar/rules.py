"""Bounded AGENTS.md rule management (stable semantic slugs + legacy compat) and anti-bloat audit."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import difflib
import hashlib
import json
from pathlib import Path
import re
import sys
from typing import Any

from agent_memory_sidecar.errors import CoreError
from agent_memory_sidecar.fs_safe import (
    STATE_FILE_NAME,
    atomic_write_bytes,
    atomic_write_json,
    default_state_dir,
    detect_secret,
    ensure_safe_file_target,
    exclusive_lock,
    logical_abs,
    rollback_files,
    sha256_bytes,
    snapshot_files,
)
from agent_memory_sidecar.sync import (
    ANTIGRAVITY_FILE_MAX_BYTES,
    GLOBAL_SOURCE_REL,
    RULES_END_MARKER,
    RULES_START_MARKER,
    check_host_override_shadow,
    host_target_paths,
    load_sync_state,
    read_host_current_sha256,
    render_host_payloads,
    split_antigravity_rules,
    write_host_projection,
)

RULE_MAX_BYTES = 1024
BLOCK_MAX_BYTES = 8192
AUDIT_WARN_RULE_BYTES = 700
AUDIT_WARN_SHARD_BYTES = 12_000
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,63}$")
LEGACY_ID_RE = re.compile(r"^rule_[0-9a-f]{12}$")
HEADING_RE = re.compile(r"^###\s+([A-Za-z0-9][A-Za-z0-9_-]{1,63})\s*$")
REF_ID_RE = re.compile(r"\b(rule_[0-9a-f]{12})\b")
BLOCK_HEADER = "## Confirmed collaboration rules"


@dataclass(frozen=True)
class RuleItem:
    rule_id: str
    when: str
    do: str
    skip: str

    def render(self) -> str:
        return (
            f"### {self.rule_id}\n"
            f"- When: {self.when}\n"
            f"- Do: {self.do}\n"
            f"- Skip: {self.skip}"
        )

    def to_dict(self) -> dict[str, Any]:
        rendered = self.render()
        return {
            "rule_id": self.rule_id,
            "when": self.when,
            "do": self.do,
            "skip": self.skip,
            "bytes": len(rendered.encode("utf-8")),
            "legacy_hash_id": bool(LEGACY_ID_RE.fullmatch(self.rule_id)),
        }


def _clean_field(value: Any, name: str) -> str:
    if not isinstance(value, str):
        raise CoreError("invalid_proposal", f"Field '{name}' must be a non-empty string.")
    cleaned = " ".join(line.strip() for line in value.replace("\r\n", "\n").splitlines() if line.strip())
    if not cleaned:
        raise CoreError("invalid_proposal", f"Field '{name}' must not be empty.")
    if any(ord(ch) < 32 and ch not in ("\t",) for ch in cleaned):
        raise CoreError("invalid_proposal", f"Field '{name}' contains unsupported control characters.")
    secret = detect_secret(cleaned)
    if secret:
        raise CoreError("secret_detected", f"Refusing secret pattern ({secret}) in field '{name}'.")
    return cleaned


def _derive_rule_id(explicit_id: str | None, when: str, do: str, skip: str) -> str:
    if explicit_id is not None and explicit_id.strip():
        slug = explicit_id.strip().lower()
        if not SLUG_RE.fullmatch(slug):
            raise CoreError(
                "invalid_proposal",
                f"Invalid rule id '{explicit_id}'. Use lowercase semantic slug matching ^[a-z0-9][a-z0-9_-]{{1,63}}$.",
            )
        return slug
    # Auto-derive readable ASCII slug if available; otherwise deterministic legacy hash ID.
    words = re.findall(r"[a-z0-9]+", f"{when} {do}".lower())
    filtered = [w for w in words if len(w) >= 2 and w not in {"when", "the", "and", "for", "with", "that", "this"}]
    if len(filtered) >= 2:
        slug = "-".join(filtered[:5])[:48].strip("-")
        if SLUG_RE.fullmatch(slug):
            return slug
    digest = hashlib.sha256(f"{when}\n{do}\n{skip}".encode("utf-8")).hexdigest()[:12]
    return f"rule_{digest}"


def parse_rule_input(
    *,
    from_json: str | None = None,
    rule_id: str | None = None,
    when: str | None = None,
    do: str | None = None,
    skip: str | None = None,
    scope: str | None = None,
) -> tuple[RuleItem, str]:
    """Accept lean CLI flags, lean JSON, or legacy 7-field JSON; return (RuleItem, scope)."""
    payload: dict[str, Any] = {}
    if from_json is not None:
        raw_text = sys.stdin.read() if from_json == "-" else (
            Path(from_json).expanduser().read_text(encoding="utf-8")
            if not from_json.lstrip().startswith("{") and Path(from_json).expanduser().is_file()
            else from_json
        )
        try:
            loaded = json.loads(raw_text)
        except json.JSONDecodeError as exc:
            raise CoreError("invalid_proposal", f"Invalid JSON rule payload: {exc}") from exc
        if not isinstance(loaded, dict):
            raise CoreError("invalid_proposal", "Rule JSON payload must be an object.")
        payload = loaded

    raw_scope = scope or payload.get("scope")
    raw_target = payload.get("instruction_target")
    if raw_scope is None and raw_target is not None:
        raw_scope = "global" if raw_target == "global_agents" else ("project" if raw_target == "project_agents" else None)
    resolved_scope = (raw_scope or "project").strip().lower()
    if resolved_scope not in ("project", "global"):
        raise CoreError("invalid_proposal", f"Scope must be 'project' or 'global', got '{resolved_scope}'.")
    if raw_target is not None:
        expected_target = "global_agents" if resolved_scope == "global" else "project_agents"
        if raw_target != expected_target:
            raise CoreError("invalid_proposal", f"scope '{resolved_scope}' conflicts with instruction_target '{raw_target}'.")

    w = _clean_field(when if when is not None else payload.get("when", payload.get("trigger")), "when")
    d = _clean_field(do if do is not None else payload.get("do", payload.get("action")), "do")
    s = _clean_field(skip if skip is not None else payload.get("skip", payload.get("skip_boundary")), "skip")
    rid = _derive_rule_id(rule_id if rule_id is not None else payload.get("id", payload.get("rule_id")), w, d, s)

    item = RuleItem(rule_id=rid, when=w, do=d, skip=s)
    size = len(item.render().encode("utf-8"))
    if size > RULE_MAX_BYTES:
        raise CoreError(
            "instruction_capacity_exceeded",
            f"Rule '{rid}' is {size} B (max {RULE_MAX_BYTES} B).",
            {"rule_id": rid, "bytes": size, "limit": RULE_MAX_BYTES},
        )
    return item, resolved_scope


def parse_managed_block(text: str) -> tuple[str, list[RuleItem], str, str, bool, str]:
    """Return (prefix, rules, suffix, eol, has_block, raw_block). Outside bytes are preserved verbatim."""
    eol = "\r\n" if "\r\n" in text else "\n"
    start_idx = text.find(RULES_START_MARKER)
    end_idx = text.find(RULES_END_MARKER)
    if start_idx == -1 and end_idx == -1:
        return text, [], "", eol, False, ""
    if start_idx == -1 or end_idx == -1 or end_idx < start_idx:
        raise CoreError("malformed_managed_block", "Unmatched agent-memory managed-block markers.")

    prefix = text[:start_idx]
    raw_block = text[start_idx : end_idx + len(RULES_END_MARKER)]
    block_body = text[start_idx + len(RULES_START_MARKER) : end_idx]
    suffix = text[end_idx + len(RULES_END_MARKER) :]

    rules: list[RuleItem] = []
    cur_id: str | None = None
    fields: dict[str, str] = {}

    def _flush() -> None:
        nonlocal cur_id, fields
        if cur_id is not None:
            if not all(k in fields for k in ("when", "do", "skip")):
                raise CoreError("malformed_managed_block", f"Rule '{cur_id}' missing When/Do/Skip fields.")
            rules.append(RuleItem(rule_id=cur_id, when=fields["when"], do=fields["do"], skip=fields["skip"]))
        cur_id = None
        fields = {}

    last_key: str | None = None
    for raw_line in block_body.replace("\r\n", "\n").splitlines():
        line = raw_line.strip()
        if not line or line == BLOCK_HEADER:
            continue
        m = HEADING_RE.match(line)
        if m:
            _flush()
            cur_id = m.group(1)
            last_key = None
            continue
        if cur_id is None:
            continue
        if line.startswith("- When:"):
            fields["when"] = line[len("- When:") :].strip()
            last_key = "when"
        elif line.startswith("- Do:"):
            fields["do"] = line[len("- Do:") :].strip()
            last_key = "do"
        elif line.startswith("- Skip:"):
            fields["skip"] = line[len("- Skip:") :].strip()
            last_key = "skip"
        elif last_key is not None:
            fields[last_key] = f"{fields[last_key]} {line}".strip()
    _flush()
    return prefix, rules, suffix, eol, True, raw_block


def render_managed_block(rules: list[RuleItem], eol: str = "\n") -> str:
    if not rules:
        return f"{RULES_START_MARKER}{eol}{BLOCK_HEADER}{eol}{RULES_END_MARKER}"
    sections = "\n\n".join(r.render() for r in rules)
    return f"{RULES_START_MARKER}\n{BLOCK_HEADER}\n\n{sections}\n{RULES_END_MARKER}".replace("\n", eol)


def _assemble_document(prefix: str, rules: list[RuleItem], suffix: str, eol: str, has_block: bool) -> tuple[str, str]:
    block = render_managed_block(rules, eol=eol)
    if has_block:
        return f"{prefix}{block}{suffix}", block
    sep = "" if not prefix else ("" if prefix.endswith(eol + eol) else (eol if prefix.endswith(eol) else eol + eol))
    return f"{prefix}{sep}{block}{eol}", block


def _check_override_shadow(target_file: Path) -> None:
    override = target_file.parent / "AGENTS.override.md"
    if override.is_file() and override.stat().st_size > 0:
        raise CoreError(
            "instruction_target_shadowed",
            f"Non-empty {override} shadows {target_file}. Resolve override first.",
        )


def resolve_rule_target(
    *,
    target: str = "project_agents",
    target_file: Path | None = None,
    cwd: Path | None = None,
    state_dir: Path | None = None,
) -> tuple[Path, str, dict[str, Any] | None]:
    """Return (file_path, target_kind, sync_state_if_global)."""
    if target_file is not None:
        # Preserve logical path without dereferencing symlinks so ensure_safe_file_target rejects them.
        return logical_abs(target_file), ("global_agents" if target == "global_agents" else "project_agents"), None
    if target == "global_agents":
        s_dir = default_state_dir(state_dir)
        state = load_sync_state(s_dir)
        editable = state.get("editable_source_root")
        if not editable:
            raise CoreError(
                "global_binding_missing",
                "Global editable_source_root is not configured. Run `agent-memory setup --apply --global-rules-source <dir>`.",
            )
        return (logical_abs(editable) / GLOBAL_SOURCE_REL), "global_agents", state
    base = logical_abs(cwd or Path.cwd())
    return (base / "AGENTS.md"), "project_agents", None


def _target_boundary(path: Path, cwd: Path | None) -> Path:
    """Use project root as boundary when target lives under it so symlinks in parent subdirs are rejected."""
    base = logical_abs(cwd or Path.cwd())
    try:
        path.relative_to(base)
        return base
    except ValueError:
        return path.parent


def _budget_bar(used: int, limit: int = BLOCK_MAX_BYTES) -> str:
    pct = min(100, round(used / limit * 100)) if limit else 0
    filled = round(pct / 5)
    return f"[{'#' * filled}{'-' * (20 - filled)}] {used:,} / {limit:,} B ({pct}%)"


def list_rules(
    *,
    target: str = "project_agents",
    target_file: Path | None = None,
    cwd: Path | None = None,
    state_dir: Path | None = None,
) -> dict[str, Any]:
    path, kind, _ = resolve_rule_target(target=target, target_file=target_file, cwd=cwd, state_dir=state_dir)
    _check_override_shadow(path)
    if not path.exists():
        return {
            "target": kind,
            "target_file": str(path),
            "rules": [],
            "count": 0,
            "block_bytes": 0,
            "budget_bytes": BLOCK_MAX_BYTES,
            "budget_bar": _budget_bar(0),
            "state_counts": {"生效中": 0},
        }
    ensure_safe_file_target(path)
    text = path.read_bytes().decode("utf-8")
    _, rules, _, eol, has_block, raw_block = parse_managed_block(text)
    block_bytes = len(raw_block.encode("utf-8")) if has_block else 0
    return {
        "target": kind,
        "target_file": str(path),
        "rules": [r.to_dict() for r in rules],
        "count": len(rules),
        "block_bytes": block_bytes,
        "budget_bytes": BLOCK_MAX_BYTES,
        "budget_bar": _budget_bar(block_bytes),
        "state_counts": {"生效中": len(rules)},
    }


def _compute_rule_plan(
    *,
    path: Path,
    kind: str,
    item: RuleItem | None = None,
    revoke_id: str | None = None,
    supersedes: list[str] | None = None,
    sync_state: dict[str, Any] | None = None,
    boundary: Path | None = None,
) -> dict[str, Any]:
    _check_override_shadow(path)
    ensure_safe_file_target(path, boundary=boundary)
    before_text = path.read_bytes().decode("utf-8") if path.exists() else ""

    prefix, rules, suffix, eol, has_block, raw_block = parse_managed_block(before_text)
    before_block = raw_block if has_block else ""
    before_bytes = len(before_block.encode("utf-8"))
    before_block_sha = sha256_bytes(before_block.encode("utf-8"))

    by_id = {r.rule_id: r for r in rules}
    remove_ids: list[str] = []
    replaced: list[dict[str, Any]] = []
    next_rules: list[RuleItem] = []

    if revoke_id is not None:
        if revoke_id not in by_id:
            return {
                "status": "blocked",
                "reason": "rule_not_found",
                "operation": "blocked",
                "target": kind,
                "target_file": str(path),
                "rule_id": revoke_id,
                "before_bytes": before_bytes,
                "projected_bytes": before_bytes,
                "budget_bytes": BLOCK_MAX_BYTES,
                "budget_bar": _budget_bar(before_bytes),
                "diff": "",
                "replaced_rules": [],
                "plan_hash": None,
            }
        replaced = [by_id[revoke_id].to_dict()]
        next_rules = [r for r in rules if r.rule_id != revoke_id]
        op = "revoke"
        active_id = revoke_id
    else:
        assert item is not None
        active_id = item.rule_id
        sup_list = [s.strip() for s in (supersedes or []) if s.strip()]
        missing_sup = [s for s in sup_list if s not in by_id]
        if missing_sup:
            raise CoreError("rule_not_found", f"Cannot supersede unknown rule_id(s): {', '.join(missing_sup)}")
        remove_ids = list(dict.fromkeys(sup_list))

        inserted = False
        for existing in rules:
            if existing.rule_id == item.rule_id:
                if existing == item and not remove_ids:
                    return {
                        "status": "noop",
                        "operation": "noop",
                        "target": kind,
                        "target_file": str(path),
                        "rule_id": item.rule_id,
                        "before_bytes": before_bytes,
                        "projected_bytes": before_bytes,
                        "budget_bytes": BLOCK_MAX_BYTES,
                        "budget_bar": _budget_bar(before_bytes),
                        "diff": "",
                        "replaced_rules": [],
                        "block_sha256": before_block_sha,
                        "plan_hash": None,
                    }
                replaced.append(existing.to_dict())
                next_rules.append(item)
                inserted = True
            elif existing.rule_id in remove_ids:
                replaced.append(existing.to_dict())
            else:
                next_rules.append(existing)
        if not inserted:
            next_rules.append(item)
        op = "consolidate" if len(replaced) > 1 else ("replace" if replaced else "deploy")

    after_text, after_block = _assemble_document(prefix, next_rules, suffix, eol, has_block)
    projected_bytes = len(after_block.encode("utf-8"))
    after_block_sha = sha256_bytes(after_block.encode("utf-8"))

    if projected_bytes > BLOCK_MAX_BYTES:
        return {
            "status": "blocked",
            "reason": "instruction_capacity_exceeded",
            "operation": "blocked",
            "target": kind,
            "target_file": str(path),
            "rule_id": active_id,
            "before_bytes": before_bytes,
            "projected_bytes": projected_bytes,
            "budget_bytes": BLOCK_MAX_BYTES,
            "budget_bar": _budget_bar(projected_bytes),
            "diff": "",
            "replaced_rules": replaced,
            "plan_hash": None,
        }

    # Pre-validate Antigravity <= 24 KB shard limit if enrolled for global edits.
    if kind == "global_agents" and sync_state and "antigravity" in (sync_state.get("targets") or {}):
        split_antigravity_rules(after_text.encode("utf-8"))

    diff = "".join(
        difflib.unified_diff(
            before_block.splitlines(keepends=True) if before_block else [],
            after_block.splitlines(keepends=True),
            fromfile=f"{path.name} (before)",
            tofile=f"{path.name} (after)",
        )
    )
    # Section-scoped plan_hash: editing Charter above managed block never falsely blocks rule updates.
    plan_payload = {
        "target": kind,
        "target_file": str(path),
        "operation": op,
        "rule_id": active_id,
        "supersedes": sorted(remove_ids),
        "block_before_sha256": before_block_sha,
        "block_after_sha256": after_block_sha,
    }
    plan_hash = sha256_bytes(json.dumps(plan_payload, sort_keys=True, separators=(",", ":")).encode("utf-8"))

    return {
        "contract_version": "rule_plan_v2",
        "status": "ready",
        "operation": op,
        "target": kind,
        "target_file": str(path),
        "rule_id": active_id,
        "before_bytes": before_bytes,
        "projected_bytes": projected_bytes,
        "budget_bytes": BLOCK_MAX_BYTES,
        "capacity": {"used": projected_bytes, "limit": BLOCK_MAX_BYTES, "remaining": BLOCK_MAX_BYTES - projected_bytes},
        "budget_bar": _budget_bar(projected_bytes),
        "diff": diff,
        "replaced_rules": replaced,
        "block_sha256": before_block_sha,
        "plan_hash": plan_hash,
        "_after_bytes": after_text.encode("utf-8"),
    }


def plan_rule(
    *,
    from_json: str | None = None,
    rule_id: str | None = None,
    when: str | None = None,
    do: str | None = None,
    skip: str | None = None,
    scope: str | None = None,
    revoke_id: str | None = None,
    supersedes: list[str] | None = None,
    target: str | None = None,
    target_file: Path | None = None,
    cwd: Path | None = None,
    state_dir: Path | None = None,
) -> dict[str, Any]:
    if revoke_id is not None:
        kind = target or ("global_agents" if scope == "global" else "project_agents")
        path, kind, sync_state = resolve_rule_target(target=kind, target_file=target_file, cwd=cwd, state_dir=state_dir)
        plan = _compute_rule_plan(path=path, kind=kind, revoke_id=revoke_id, sync_state=sync_state, boundary=_target_boundary(path, cwd))
    else:
        item, resolved_scope = parse_rule_input(
            from_json=from_json, rule_id=rule_id, when=when, do=do, skip=skip, scope=scope
        )
        kind = target or ("global_agents" if resolved_scope == "global" else "project_agents")
        path, kind, sync_state = resolve_rule_target(target=kind, target_file=target_file, cwd=cwd, state_dir=state_dir)
        plan = _compute_rule_plan(path=path, kind=kind, item=item, supersedes=supersedes, sync_state=sync_state, boundary=_target_boundary(path, cwd))
    plan.pop("_after_bytes", None)
    return plan


def apply_rule(
    *,
    from_json: str | None = None,
    rule_id: str | None = None,
    when: str | None = None,
    do: str | None = None,
    skip: str | None = None,
    scope: str | None = None,
    revoke_id: str | None = None,
    supersedes: list[str] | None = None,
    yes: bool = False,
    plan_hash: str | None = None,
    target: str | None = None,
    target_file: Path | None = None,
    cwd: Path | None = None,
    state_dir: Path | None = None,
) -> dict[str, Any]:
    if not yes and not plan_hash:
        raise CoreError(
            "confirmation_required",
            "Refusing unconfirmed rule write. Preview with `rule plan`, confirm with the user, then pass --yes or --plan-hash <sha256>.",
        )

    s_dir = default_state_dir(state_dir)
    if revoke_id is not None:
        kind = target or ("global_agents" if scope == "global" else "project_agents")
        item = None
    else:
        item, resolved_scope = parse_rule_input(
            from_json=from_json, rule_id=rule_id, when=when, do=do, skip=skip, scope=scope
        )
        kind = target or ("global_agents" if resolved_scope == "global" else "project_agents")

    with exclusive_lock(s_dir):
        path, kind, sync_state = resolve_rule_target(target=kind, target_file=target_file, cwd=cwd, state_dir=s_dir)
        bound = _target_boundary(path, cwd)
        plan = _compute_rule_plan(
            path=path,
            kind=kind,
            item=item,
            revoke_id=revoke_id,
            supersedes=supersedes,
            sync_state=sync_state,
            boundary=bound,
        )
        if plan["status"] == "blocked":
            raise CoreError(plan.get("reason", "rule_blocked"), f"Rule change blocked: {plan.get('reason')}", plan)
        if plan["status"] == "noop":
            plan.pop("_after_bytes", None)
            plan["applied"] = False
            return plan
        if plan_hash is not None and plan_hash.strip().lower() != plan["plan_hash"]:
            raise CoreError(
                "stale_plan",
                "Provided --plan-hash does not match current locked managed-block state. Re-run `rule plan`.",
                {"expected_plan_hash": plan["plan_hash"]},
            )

        after_bytes: bytes = plan.pop("_after_bytes")

        # For global rules, verify enrolled hosts have no manual drift/overrides before writing, then project with rollback.
        projected_hosts: dict[str, str] = {}
        if kind == "global_agents" and sync_state is not None and target_file is None:
            targets = dict(sync_state.get("targets") or {})
            bindings = dict(sync_state.get("bindings") or {})
            drifted: list[str] = []
            affected_paths: list[Path] = [path]
            for host, raw_root in targets.items():
                t_root = logical_abs(raw_root)
                check_host_override_shadow(host, t_root)
                cur_sha = read_host_current_sha256(host, t_root)
                last_sha = (bindings.get(host) or {}).get("target_file_sha256")
                if cur_sha is not None and last_sha is not None and cur_sha != last_sha:
                    drifted.append(host)
                affected_paths.extend(host_target_paths(host, t_root))
            if drifted:
                raise CoreError(
                    "global_instruction_drift",
                    f"Enrolled host(s) drifted from last synced state: {', '.join(drifted)}. Run `agent-memory sync` first.",
                    {"drifted_hosts": drifted},
                )
            for host in targets:
                render_host_payloads(host, after_bytes)

            snaps = snapshot_files(affected_paths)
            try:
                atomic_write_bytes(path, after_bytes, boundary=path.parent)
                new_source_sha = sha256_bytes(after_bytes)
                now = datetime.now(timezone.utc).isoformat()
                for host, raw_root in targets.items():
                    t_root = logical_abs(raw_root)
                    written_sha = write_host_projection(host, t_root, after_bytes)
                    projected_hosts[host] = written_sha
                    bindings[host] = {
                        "source_commit": sync_state.get("source_commit"),
                        "source_file_sha256": new_source_sha,
                        "target_file_sha256": written_sha,
                        "updated_at": now,
                    }
                sync_state["source_file_sha256"] = new_source_sha
                sync_state["bindings"] = bindings
                atomic_write_json(s_dir / STATE_FILE_NAME, sync_state)
            except Exception as exc:
                rollback_files(snaps, cause=exc)
                raise
        else:
            atomic_write_bytes(path, after_bytes, boundary=bound)

        plan["applied"] = True
        plan["projected_hosts"] = projected_hosts
        plan["publication_required"] = kind == "global_agents" and target_file is None
        return plan


def _token_set(text: str) -> set[str]:
    low = text.lower()
    return set(re.findall(r"[a-z0-9_]{3,}", low)) | set(re.findall(r"(?=([\u4e00-\u9fff]{2}))", low))


def audit_rules(
    *,
    target: str = "global_agents",
    target_file: Path | None = None,
    cwd: Path | None = None,
    state_dir: Path | None = None,
) -> dict[str, Any]:
    """Read-only anti-bloat, cross-reference, capacity, and overlap audit."""
    targets = ["global_agents", "project_agents"] if target == "all" and target_file is None else [target]
    reports: list[dict[str, Any]] = []

    for kind in targets:
        try:
            path, resolved_kind, _ = resolve_rule_target(target=kind, target_file=target_file, cwd=cwd, state_dir=state_dir)
        except CoreError as exc:
            if target == "all" and exc.code == "global_binding_missing":
                continue
            raise
        if not path.exists():
            reports.append({"target": resolved_kind, "target_file": str(path), "exists": False, "findings": []})
            continue

        ensure_safe_file_target(path)
        raw = path.read_bytes()
        text = raw.decode("utf-8")
        prefix, rules, suffix, eol, has_block, raw_block = parse_managed_block(text)
        block_bytes = len(raw_block.encode("utf-8")) if has_block else 0
        charter_bytes = len((prefix + suffix).encode("utf-8"))

        findings: list[dict[str, Any]] = []
        rule_ids = {r.rule_id for r in rules}

        # 1. Antigravity shard budget checks (for global rules).
        shards: dict[str, int] | None = None
        if resolved_kind == "global_agents":
            try:
                c_bytes, r_bytes = split_antigravity_rules(raw)
                shards = {"01-global-charter.md": len(c_bytes), "02-confirmed-rules.md": len(r_bytes)}
                for name, sz in shards.items():
                    if sz > AUDIT_WARN_SHARD_BYTES:
                        findings.append({"severity": "warn", "kind": "antigravity_shard_headroom", "target": name, "bytes": sz, "limit": ANTIGRAVITY_FILE_MAX_BYTES})
            except CoreError as exc:
                findings.append({"severity": "error", "kind": exc.code, "detail": exc.detail})

        # 2. Managed block headroom.
        if block_bytes >= int(BLOCK_MAX_BYTES * 0.70):
            findings.append({"severity": "warn", "kind": "block_budget_pressure", "bytes": block_bytes, "limit": BLOCK_MAX_BYTES})

        # 3. Charter -> Rule cross-references & legacy hash IDs.
        charter_refs = sorted(set(REF_ID_RE.findall(prefix + suffix)))
        dangling_refs = [ref for ref in charter_refs if ref not in rule_ids]
        for ref in dangling_refs:
            findings.append({"severity": "error", "kind": "dangling_charter_ref", "rule_id": ref})

        legacy_ids = [r.rule_id for r in rules if LEGACY_ID_RE.fullmatch(r.rule_id)]
        if legacy_ids:
            findings.append({
                "severity": "info",
                "kind": "legacy_hash_ids_upgradeable",
                "count": len(legacy_ids),
                "rule_ids": legacy_ids,
                "hint": "Compatible as-is; rename to readable semantic slugs opportunistically on next edit.",
            })

        # 4. Oversized rules & high-overlap pairs.
        charter_tokens = _token_set(prefix + suffix)
        rule_tokens: list[tuple[RuleItem, set[str]]] = []
        for r in rules:
            r_bytes_len = len(r.render().encode("utf-8"))
            if r_bytes_len > AUDIT_WARN_RULE_BYTES:
                findings.append({
                    "severity": "warn",
                    "kind": "oversized_rule",
                    "rule_id": r.rule_id,
                    "bytes": r_bytes_len,
                    "hint": "Consider tightening or demoting multi-step workflow details to an on-demand skill.",
                })
            toks = _token_set(f"{r.when} {r.do} {r.skip}")
            if toks and charter_tokens:
                overlap = len(toks & charter_tokens) / max(1, len(toks))
                if overlap >= 0.45:
                    findings.append({
                        "severity": "info",
                        "kind": "charter_rule_overlap",
                        "rule_id": r.rule_id,
                        "overlap_ratio": round(overlap, 2),
                    })
            rule_tokens.append((r, toks))

        for i in range(len(rule_tokens)):
            r1, t1 = rule_tokens[i]
            for j in range(i + 1, len(rule_tokens)):
                r2, t2 = rule_tokens[j]
                if not t1 or not t2:
                    continue
                jaccard = len(t1 & t2) / len(t1 | t2)
                if jaccard >= 0.35:
                    findings.append({
                        "severity": "info",
                        "kind": "rule_pair_overlap",
                        "rule_ids": [r1.rule_id, r2.rule_id],
                        "jaccard": round(jaccard, 2),
                    })

        reports.append({
            "target": resolved_kind,
            "target_file": str(path),
            "exists": True,
            "total_bytes": len(raw),
            "charter_bytes": charter_bytes,
            "block_bytes": block_bytes,
            "budget_bytes": BLOCK_MAX_BYTES,
            "budget_bar": _budget_bar(block_bytes),
            "rule_count": len(rules),
            "antigravity_shards": shards,
            "charter_refs": charter_refs,
            "dangling_refs": dangling_refs,
            "findings": findings,
        })

    return {"reports": reports, "finding_count": sum(len(r["findings"]) for r in reports)}
