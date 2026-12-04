from __future__ import annotations

import hashlib
import json
import re
import shutil
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .errors import CoreError
from .file_security import assert_physical_regular_file, logical_absolute, read_physical_regular_bytes
from .identity import ProjectIdentity
from .instruction_sync import (
    CONTRACT as SYNC_CONTRACT,
    HOST_ENV,
    OVERRIDE_HOSTS,
    _binding as read_host_binding,
    _desired_files,
    _host_matches,
    _host_relpaths,
    _host_state_hash,
    _json as canonical_json_bytes,
    _project_antigravity_rules,
    _read_host_files,
    default_state_dir,
)
from .instructions import (
    ConfirmedRule,
    FilePlan,
    InstructionRepository,
    RuleView,
    _nonempty,
    assert_physical_directory,
    atomic_write,
    normalize_supersedes,
    read_document,
)
from .proposal import RuleProposal
from .rule_journal import FileTransactionCoordinator, PlannedWrite
from .rule_preview import compute_rule_plan_hash, plan_revoke, plan_rule

SHA64_RE = re.compile(r"^[0-9a-f]{64}$")

__all__ = [
    "FileTransactionCoordinator",
    "MutationResult",
    "RuleService",
    "list_instruction_rules",
]


def _validate_plan_hash(plan_hash: str | None) -> str:
    value = (plan_hash or "").strip().casefold()
    if not SHA64_RE.fullmatch(value):
        raise CoreError(
            "invalid_request",
            "--plan-hash must be the 64-character SHA-256 returned by `agent-memory rule plan`",
        )
    return value


def list_instruction_rules(
    *,
    identity: ProjectIdentity,
    target: str | None = None,
    repository: InstructionRepository | None = None,
) -> dict[str, Any]:
    if target not in {None, "global_agents", "project_agents"}:
        raise CoreError("invalid_request", "target must be global_agents or project_agents", target=target)
    repo = repository or InstructionRepository()
    snapshots = repo.list_targets(identity=identity, target=target)
    views = [
        RuleView(rule=rule, path=snapshot.path, shadowed=snapshot.shadowed)
        for snapshot in snapshots
        for rule in snapshot.rules
    ]
    return {
        "rules": [view.to_dict() for view in views],
        "targets": [snapshot.capacity_dict() for snapshot in snapshots],
        "state_counts": {
            "生效中": sum(not view.shadowed for view in views),
            "已停用": sum(view.shadowed for view in views),
        },
    }


@dataclass(frozen=True)
class MutationResult:
    action: str
    rule: ConfirmedRule
    primary_plan: FilePlan
    updated_paths: tuple[str, ...]
    publication_required: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "action": self.action,
            "user_status": "已停用" if self.action == "revoked" else "生效中",
            "rule": self.rule.to_dict(),
            "files": [self.primary_plan.to_dict()],
            "projected_targets": list(self.updated_paths),
            "diff": self.primary_plan.unified_diff(),
            "budget_bar": self.primary_plan.budget_bar(),
            "publication_required": self.publication_required,
        }


class RuleService:
    def __init__(
        self,
        *,
        identity: ProjectIdentity,
        state_dir: Path | str | None = None,
        repository: InstructionRepository | None = None,
    ) -> None:
        self.identity = identity
        self.state_dir = default_state_dir(state_dir)
        self.repository = repository or InstructionRepository(state_dir=self.state_dir)
        self.coordinator = FileTransactionCoordinator(
            journal_root=self.state_dir / "transactions",
            repository=self.repository,
            atomic_writer=atomic_write,
            rmtree=shutil.rmtree,
        )

    def list(self, *, target: str | None = None) -> dict[str, Any]:
        return list_instruction_rules(
            identity=self.identity,
            target=target,
            repository=self.repository,
        )

    def plan_deploy(
        self,
        *,
        proposal: RuleProposal,
        supersedes: str | Sequence[str] | None = None,
        target_file: Path | None = None,
    ) -> dict[str, Any]:
        if target_file is not None or proposal.scope == "project":
            resolved = logical_absolute(
                target_file or self.repository.target_path(target=proposal.instruction_target, identity=self.identity)
            )
            return plan_rule(proposal=proposal, target_file=resolved, supersedes=supersedes)
        try:
            ctx = self._load_global_context()
        except CoreError as exc:
            return self._blocked_global_plan(
                target="global_agents",
                exc=exc,
                proposal_sha256=proposal.proposal_sha256,
                supersedes=normalize_supersedes(supersedes),
            )
        validator = (lambda after: _project_antigravity_rules(after)) if "antigravity" in ctx["targets"] else None
        return plan_rule(
            proposal=proposal,
            target_file=ctx["source_file"],
            supersedes=supersedes,
            shadowed=ctx["shadowed"],
            post_validator=validator,
        )

    def plan_revocation(
        self,
        *,
        rule_id: str,
        target_file: Path | None = None,
    ) -> tuple[str, str, dict[str, Any]]:
        if target_file is not None:
            resolved = logical_absolute(target_file)
            project_path = self.repository.target_path(target="project_agents", identity=self.identity)
            target_kind = "project_agents" if resolved == project_path else "global_agents"
            scope = "project" if target_kind == "project_agents" else "global"
            return scope, target_kind, plan_revoke(rule_id=rule_id, target_file=resolved, target=target_kind)  # type: ignore[arg-type]
        view = self.repository.find_rule(rule_id=rule_id, identity=self.identity)
        if view.rule.target == "project_agents":
            return "project", "project_agents", plan_revoke(rule_id=rule_id, target_file=view.path, target="project_agents")
        try:
            ctx = self._load_global_context()
        except CoreError as exc:
            return "global", "global_agents", self._blocked_global_plan(target="global_agents", exc=exc, rule_id=rule_id)
        validator = (lambda after: _project_antigravity_rules(after)) if "antigravity" in ctx["targets"] else None
        return (
            "global",
            "global_agents",
            plan_revoke(
                rule_id=rule_id,
                target_file=ctx["source_file"],
                target="global_agents",
                shadowed=ctx["shadowed"],
                post_validator=validator,
            ),
        )

    def apply(
        self,
        *,
        proposal: RuleProposal,
        plan_hash: str,
        supersedes: str | Sequence[str] | None = None,
    ) -> MutationResult:
        expected_hash = _validate_plan_hash(plan_hash)
        normalized = normalize_supersedes(supersedes)
        if proposal.scope == "project":
            return self._apply_project_deploy(proposal=proposal, expected_hash=expected_hash, supersedes=normalized)
        return self._apply_global_mutation(
            expected_hash=expected_hash,
            build_plan=lambda src_path: self.repository.plan_deploy(
                proposal=proposal,
                identity=self.identity,
                supersedes=normalized,
                path=src_path,
            ),
            proposal_sha256=proposal.proposal_sha256,
            rule_id=None,
            supersedes=normalized,
        )

    deploy = apply

    def revoke(self, *, rule_id: str, plan_hash: str) -> MutationResult:
        expected_hash = _validate_plan_hash(plan_hash)
        view = self.repository.find_rule(rule_id=rule_id, identity=self.identity)
        if view.rule.target == "project_agents":
            return self._apply_project_revoke(rule_id=view.rule.rule_id, expected_hash=expected_hash)
        return self._apply_global_mutation(
            expected_hash=expected_hash,
            build_plan=lambda src_path: self.repository.plan_revoke(
                rule_id=view.rule.rule_id,
                identity=self.identity,
                path=src_path,
                target="global_agents",
            ),
            proposal_sha256=None,
            rule_id=view.rule.rule_id,
            supersedes=(),
        )

    def _apply_project_deploy(
        self,
        *,
        proposal: RuleProposal,
        expected_hash: str,
        supersedes: tuple[str, ...],
    ) -> MutationResult:
        target_path = self.repository.target_path(target="project_agents", identity=self.identity)
        self.coordinator.recover()
        with self.repository.lock_paths([target_path]):
            plan = self.repository.plan_deploy(proposal=proposal, identity=self.identity, supersedes=supersedes)
            actual_hash = compute_rule_plan_hash(
                instruction_target="project_agents",
                target_path=plan.path,
                target_before_sha256=_sha256(plan.before),
                target_after_sha256=_sha256(plan.after),
                operation=plan.action,
                proposal_sha256=proposal.proposal_sha256,
                supersedes=supersedes,
            )
            if actual_hash != expected_hash:
                raise CoreError(
                    "stale_plan",
                    "Project AGENTS.md changed after `rule plan`; inspect a fresh plan before applying",
                    path=str(plan.path),
                )
            if plan.action != "noop":
                self.coordinator.apply_writes(
                    writes=(PlannedWrite.from_file_plan(plan),),
                    already_locked=True,
                )
            return MutationResult(
                action=plan.action,
                rule=plan.rule,
                primary_plan=plan,
                updated_paths=(str(plan.path),),
                publication_required=False,
            )

    def _apply_project_revoke(self, *, rule_id: str, expected_hash: str) -> MutationResult:
        target_path = self.repository.target_path(target="project_agents", identity=self.identity)
        self.coordinator.recover()
        with self.repository.lock_paths([target_path]):
            plan = self.repository.plan_revoke(
                rule_id=rule_id,
                identity=self.identity,
                path=target_path,
                target="project_agents",
            )
            if _nonempty(target_path.with_name("AGENTS.override.md")):
                raise CoreError("instruction_target_shadowed", "Project target is shadowed by AGENTS.override.md")
            actual_hash = compute_rule_plan_hash(
                instruction_target="project_agents",
                target_path=plan.path,
                target_before_sha256=_sha256(plan.before),
                target_after_sha256=_sha256(plan.after),
                operation=plan.action,
                rule_id=rule_id,
            )
            if actual_hash != expected_hash:
                raise CoreError(
                    "stale_plan",
                    "Project AGENTS.md changed after `rule plan`; inspect a fresh plan before applying",
                    path=str(plan.path),
                )
            self.coordinator.apply_writes(
                writes=(PlannedWrite.from_file_plan(plan),),
                already_locked=True,
            )
            return MutationResult(
                action="revoked",
                rule=plan.rule,
                primary_plan=plan,
                updated_paths=(str(plan.path),),
                publication_required=False,
            )

    def _apply_global_mutation(
        self,
        *,
        expected_hash: str,
        build_plan: Any,
        proposal_sha256: str | None,
        rule_id: str | None,
        supersedes: tuple[str, ...],
    ) -> MutationResult:
        self.coordinator.recover()
        config_path = self.state_dir / "instruction-sync.json"
        sync_recovery = self.state_dir / "instruction-sync-recovery.json"
        prelim = self._load_global_context()
        lock_list = [
            config_path,
            sync_recovery,
            prelim["source_file"],
            *(home / rel for name, home in prelim["targets"].items() for rel in _host_relpaths(name)),
        ]
        with self.repository.lock_paths(lock_list):
            ctx = self._load_global_context()
            fresh_locks = {
                logical_absolute(p)
                for p in (
                    config_path,
                    sync_recovery,
                    ctx["source_file"],
                    *(home / rel for name, home in ctx["targets"].items() for rel in _host_relpaths(name)),
                )
            }
            if fresh_locks != {logical_absolute(p) for p in lock_list}:
                raise CoreError(
                    "stale_plan",
                    "Enrolled global host set changed while waiting for the lock; inspect a fresh plan before applying",
                )
            if ctx["shadowed"]:
                raise CoreError("instruction_target_shadowed", "Global target is shadowed by AGENTS.override.md")
            source_file: Path = ctx["source_file"]
            plan: FilePlan = build_plan(source_file)
            actual_hash = compute_rule_plan_hash(
                instruction_target="global_agents",
                target_path=plan.path,
                target_before_sha256=_sha256(plan.before),
                target_after_sha256=_sha256(plan.after),
                operation=plan.action,
                proposal_sha256=proposal_sha256,
                rule_id=rule_id,
                supersedes=supersedes,
            )
            if actual_hash != expected_hash:
                raise CoreError(
                    "stale_plan",
                    "Global source changed after `rule plan`; inspect a fresh plan before applying",
                    path=str(source_file),
                )
            targets: dict[str, Path] = ctx["targets"]
            desired_by_host = {name: _desired_files(name, plan.after) for name in targets}
            if plan.action == "noop":
                return MutationResult(
                    action="noop",
                    rule=plan.rule,
                    primary_plan=plan,
                    updated_paths=(str(source_file),),
                    publication_required=False,
                )

            writes: list[PlannedWrite] = [PlannedWrite.from_file_plan(plan)]
            projected_paths: list[str] = [str(source_file)]
            before_by_host: dict[str, dict[str, bytes | None]] = ctx["before_by_host"]
            for name, home in targets.items():
                for rel, after_raw in desired_by_host[name].items():
                    dst = home / rel
                    before_raw = before_by_host[name][rel]
                    writes.append(
                        PlannedWrite(
                            path=dst,
                            existed=before_raw is not None,
                            before=before_raw or b"",
                            after=after_raw,
                        )
                    )
                    projected_paths.append(str(dst))

            after_digest = _sha256(plan.after)
            now_iso = datetime.now(UTC).isoformat()
            saved_doc = dict(ctx["saved"])
            prev_bindings = saved_doc.get("bindings") if isinstance(saved_doc.get("bindings"), dict) else {}
            next_bindings: dict[str, dict[str, str]] = {}
            source_commit = str(saved_doc.get("source_commit") or "local-editable")
            for name, home in targets.items():
                thash = _host_state_hash(name, desired_by_host[name])
                assert thash is not None
                old_b = prev_bindings.get(name) if isinstance(prev_bindings, dict) else None
                src_root_val = (
                    str(old_b["source_root"])
                    if isinstance(old_b, dict) and old_b.get("source_root")
                    else str(ctx["editable_root"])
                )
                src_commit_val = (
                    str(old_b["source_commit"])
                    if isinstance(old_b, dict) and old_b.get("source_commit")
                    else source_commit
                )
                next_bindings[name] = {
                    "source_root": src_root_val,
                    "source_commit": src_commit_val,
                    "source_file_sha256": after_digest,
                    "target_file_sha256": thash,
                    "updated_at": now_iso,
                }
            saved_doc["contract_version"] = SYNC_CONTRACT
            saved_doc["editable_source_root"] = str(ctx["editable_root"])
            saved_doc["source_file_sha256"] = after_digest
            saved_doc["targets"] = {k: str(v) for k, v in targets.items()}
            saved_doc["bindings"] = next_bindings
            writes.append(
                PlannedWrite(
                    path=config_path,
                    existed=ctx["config_existed"],
                    before=ctx["config_before"],
                    after=canonical_json_bytes(saved_doc),
                )
            )
            self.coordinator.apply_writes(writes=writes, already_locked=True)
            return MutationResult(
                action="revoked" if rule_id is not None else plan.action,
                rule=plan.rule,
                primary_plan=plan,
                updated_paths=tuple(projected_paths),
                publication_required=True,
            )

    def _load_global_context(self) -> dict[str, Any]:
        sync_recovery = self.state_dir / "instruction-sync-recovery.json"
        if (
            assert_physical_regular_file(
                sync_recovery,
                allow_missing=True,
                allow_missing_parent=True,
                unsafe_code="store_unsafe",
            )
            is not None
        ):
            raise CoreError(
                "pending_transaction_present",
                "Interrupted sync recovery journal exists; inspect before mutating global rules",
                journal=str(sync_recovery),
            )
        legacy_tx = self.repository.codex_home / "agent-memory-sidecar" / "transactions"
        if legacy_tx.is_dir() and any(
            d.is_dir() and not d.name.startswith((".cleanup-tx_", ".staging-tx_"))
            for d in legacy_tx.iterdir()
        ):
            raise CoreError(
                "pending_transaction_present",
                "Interrupted legacy v2 transaction journal exists; inspect before mutating global rules",
                journal=str(legacy_tx),
            )
        config_path = self.state_dir / "instruction-sync.json"
        config_existed, config_before = read_physical_regular_bytes(
            config_path,
            allow_missing_parent=True,
            unsafe_code="instruction_sync_state_invalid",
        )
        saved: dict[str, Any] = {}
        if config_existed:
            try:
                parsed = json.loads(config_before.decode("utf-8"))
                if not isinstance(parsed, dict):
                    raise ValueError("object expected")
                saved = parsed
            except (UnicodeError, ValueError) as exc:
                raise CoreError("instruction_sync_state_invalid", "instruction-sync.json is invalid") from exc

        editable_raw = saved.get("editable_source_root")
        if not isinstance(editable_raw, str) or not editable_raw.strip():
            raise CoreError(
                "global_binding_missing",
                "Global rules require a bound editable canonical source; run `agent-memory setup --apply --global-rules-source <dir>`",
            )
        editable_root = logical_absolute(editable_raw)
        assert_physical_directory(editable_root)
        source_file = editable_root / "global" / "AGENTS.md"
        source_snapshot = read_document(path=source_file, target="global_agents")
        if not source_snapshot.existed:
            raise CoreError("global_source_missing", "Editable canonical source is missing global/AGENTS.md", path=str(source_file))

        raw_targets = saved.get("targets")
        if isinstance(raw_targets, dict) and raw_targets:
            if set(raw_targets) - set(HOST_ENV):
                raise CoreError("instruction_sync_state_invalid", "Unknown host in instruction-sync.json")
            targets = {name: logical_absolute(path) for name, path in raw_targets.items()}
        else:
            targets = {"codex": self.repository.codex_home}

        shadowed = any(
            name in OVERRIDE_HOSTS and _nonempty(home / "AGENTS.override.md")
            for name, home in targets.items()
        )
        before_by_host: dict[str, dict[str, bytes | None]] = {}
        expected_source_sha = saved.get("source_file_sha256")
        if isinstance(expected_source_sha, str) and expected_source_sha and source_snapshot.file_sha256 != expected_source_sha:
            synced_root_raw = saved.get("source_root")
            if isinstance(synced_root_raw, str) and synced_root_raw.strip():
                synced_file = logical_absolute(synced_root_raw) / "global" / "AGENTS.md"
                if synced_file.is_file() and _sha256(synced_file.read_bytes()) == expected_source_sha:
                    raise CoreError(
                        "editable_source_behind_synced",
                        "Editable global checkout differs from the synchronized main snapshot; run `git pull --ff-only` in editable_source_root before planning global rule edits",
                        editable_source_root=str(editable_root),
                        synced_commit=saved.get("source_commit"),
                    )
            raise CoreError(
                "global_instruction_drift",
                "Editable global/AGENTS.md differs from recorded synchronization state",
                source_path=str(source_file),
            )

        for name, home in targets.items():
            current = _read_host_files(home, name)
            before_by_host[name] = current
            desired_current = _desired_files(name, source_snapshot.data)
            binding = read_host_binding(home, saved, name)
            cur_hash = _host_state_hash(name, current)
            if not _host_matches(current, desired_current) or (
                binding is not None and cur_hash != binding["target_file_sha256"]
            ):
                raise CoreError(
                    "global_instruction_drift",
                    "Canonical editable source and enrolled local host target do not have full-document parity",
                    host=name,
                    source_path=str(source_file),
                    target_home=str(home),
                )

        return {
            "saved": saved,
            "config_existed": config_existed,
            "config_before": config_before,
            "editable_root": editable_root,
            "source_file": source_file,
            "source_snapshot": source_snapshot,
            "targets": targets,
            "before_by_host": before_by_host,
            "shadowed": shadowed,
        }

    def _blocked_global_plan(
        self,
        *,
        target: str,
        exc: CoreError,
        proposal_sha256: str | None = None,
        rule_id: str | None = None,
        supersedes: Sequence[str] = (),
    ) -> dict[str, Any]:
        fallback_path = self.repository.target_path(target="global_agents", identity=self.identity)
        payload: dict[str, Any] = {
            "contract_version": "rule_plan_v2",
            "instruction_target": target,
            "target_path": str(fallback_path),
            "target_before_sha256": None,
            "replaced_rules": [],
            "before_bytes": 0,
            "budget_bytes": 8192,
            "status": "blocked",
            "operation": "blocked",
            "plan_hash": None,
            "projected_bytes": None,
            "target_after_sha256": None,
            "error_code": exc.code,
            "error_message": exc.message,
            "capacity": None,
            "budget_bar": "[░░░░░░░░░░] 0 / 8,192 B (0.0%)",
            "diff": "",
        }
        if proposal_sha256 is not None:
            payload["proposal_sha256"] = proposal_sha256
            payload["supersedes"] = list(supersedes)
        if rule_id is not None:
            payload["rule_id"] = rule_id
        return payload


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
