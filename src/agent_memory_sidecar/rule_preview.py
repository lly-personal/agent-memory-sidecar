from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any, Callable, Sequence

from .errors import CoreError
from .file_security import logical_absolute
from .instructions import (
    MAX_MANAGED_BLOCK_BYTES,
    DocumentSnapshot,
    FilePlan,
    InstructionTarget,
    _assert_writable,
    _nonempty,
    format_budget_bar,
    normalize_supersedes,
    plan_deploy,
    plan_replace,
    read_document,
    validate_rule_id,
)
from .proposal import RuleProposal


PLAN_CONTRACT = "rule_plan_v2"
PLAN_HASH_CONTRACT = "rule_plan_hash_v1"


def compute_rule_plan_hash(
    *,
    instruction_target: InstructionTarget,
    target_path: Path | str,
    target_before_sha256: str,
    target_after_sha256: str,
    operation: str,
    proposal_sha256: str | None = None,
    rule_id: str | None = None,
    supersedes: Sequence[str] = (),
) -> str:
    payload = {
        "contract_version": PLAN_HASH_CONTRACT,
        "instruction_target": instruction_target,
        "operation": operation,
        "proposal_sha256": proposal_sha256,
        "rule_id": rule_id,
        "supersedes": list(supersedes),
        "target_after_sha256": target_after_sha256,
        "target_before_sha256": target_before_sha256,
        "target_path": str(logical_absolute(target_path)),
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _projection(
    planner: Callable[[], FilePlan],
    *,
    before_bytes: int,
    instruction_target: InstructionTarget,
    target_path: Path,
    target_before_sha256: str,
    proposal_sha256: str | None = None,
    rule_id: str | None = None,
    supersedes: Sequence[str] = (),
    post_validator: Callable[[bytes], None] | None = None,
) -> dict[str, Any]:
    try:
        plan = planner()
        if post_validator is not None:
            post_validator(plan.after)
    except CoreError as exc:
        projected = exc.details.get("projected_bytes")
        return {
            "status": "blocked",
            "operation": "blocked",
            "plan_hash": None,
            "projected_bytes": projected,
            "target_after_sha256": None,
            "error_code": exc.code,
            "error_message": exc.message,
            "capacity": exc.details.get("capacity"),
            "budget_bar": (
                format_budget_bar(before_bytes, int(projected))
                if isinstance(projected, int)
                else format_budget_bar(before_bytes, before_bytes)
            ),
            "diff": "",
        }
    projected = int(plan.to_dict()["projected_managed_block_bytes"])
    after_sha = hashlib.sha256(plan.after).hexdigest()
    plan_hash = compute_rule_plan_hash(
        instruction_target=instruction_target,
        target_path=target_path,
        target_before_sha256=target_before_sha256,
        target_after_sha256=after_sha,
        operation=plan.action,
        proposal_sha256=proposal_sha256,
        rule_id=rule_id,
        supersedes=supersedes,
    )
    return {
        "status": "noop" if plan.action == "noop" else "ready",
        "operation": plan.action,
        "plan_hash": plan_hash,
        "projected_bytes": projected,
        "target_after_sha256": after_sha,
        "error_code": None,
        "error_message": None,
        "capacity": plan.capacity_dict(),
        "budget_bar": plan.budget_bar(),
        "diff": plan.unified_diff(),
    }


def plan_rule(
    *,
    proposal: RuleProposal,
    target_file: Path,
    supersedes: str | Sequence[str] | None = None,
    shadowed: bool | None = None,
    post_validator: Callable[[bytes], None] | None = None,
) -> dict[str, Any]:
    """Read-only rule plan with Unified Diff, 8 KiB budget bar, replaced clauses, and plan_hash."""
    is_shadowed = _nonempty(target_file.with_name("AGENTS.override.md")) if shadowed is None else shadowed
    snapshot = read_document(
        path=target_file,
        target=proposal.instruction_target,
        shadowed=is_shadowed,
    )
    selected = normalize_supersedes(supersedes)
    replaced = [rule.to_dict() for rule in snapshot.rules if rule.rule_id in selected]
    return {
        "contract_version": PLAN_CONTRACT,
        "instruction_target": proposal.instruction_target,
        "target_path": str(snapshot.path),
        "target_before_sha256": snapshot.file_sha256,
        "proposal_sha256": proposal.proposal_sha256,
        "supersedes": list(selected),
        "replaced_rules": replaced,
        "before_bytes": snapshot.managed_block_bytes,
        "budget_bytes": MAX_MANAGED_BLOCK_BYTES,
        **_projection(
            lambda: plan_deploy(snapshot=snapshot, proposal=proposal, supersedes=selected),
            before_bytes=snapshot.managed_block_bytes,
            instruction_target=proposal.instruction_target,
            target_path=snapshot.path,
            target_before_sha256=snapshot.file_sha256,
            proposal_sha256=proposal.proposal_sha256,
            supersedes=selected,
            post_validator=post_validator,
        ),
    }


def plan_revoke(
    *,
    rule_id: str,
    target_file: Path,
    target: InstructionTarget,
    shadowed: bool | None = None,
    post_validator: Callable[[bytes], None] | None = None,
) -> dict[str, Any]:
    """Read-only revocation plan with Unified Diff, budget bar, and plan_hash."""
    safe = validate_rule_id(rule_id)
    is_shadowed = _nonempty(target_file.with_name("AGENTS.override.md")) if shadowed is None else shadowed
    snapshot: DocumentSnapshot = read_document(
        path=target_file,
        target=target,
        shadowed=is_shadowed,
    )
    matches = [rule for rule in snapshot.rules if rule.rule_id == safe]

    def _build() -> FilePlan:
        if len(matches) != 1:
            raise CoreError("deployed_rule_not_found", "confirmed rule does not exist in the selected target", rule_id=safe)
        _assert_writable(snapshot)
        updated = tuple(rule for rule in snapshot.rules if rule.rule_id != safe)
        return plan_replace(snapshot=snapshot, rules=updated, rule=matches[0], action="revoked")

    return {
        "contract_version": PLAN_CONTRACT,
        "instruction_target": target,
        "target_path": str(snapshot.path),
        "target_before_sha256": snapshot.file_sha256,
        "rule_id": safe,
        "replaced_rules": [rule.to_dict() for rule in matches],
        "before_bytes": snapshot.managed_block_bytes,
        "budget_bytes": MAX_MANAGED_BLOCK_BYTES,
        **_projection(
            _build,
            before_bytes=snapshot.managed_block_bytes,
            instruction_target=target,
            target_path=snapshot.path,
            target_before_sha256=snapshot.file_sha256,
            rule_id=safe,
            post_validator=post_validator,
        ),
    }


# Backward-compatible alias
preview_rule = plan_rule


def main(argv: Sequence[str] | None = None) -> int:
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if callable(getattr(stream, "reconfigure", None)):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Plan one rule revision without writing state.")
    parser.add_argument("--target-file", type=Path, required=True)
    parser.add_argument("--supersedes", action="append")
    args = parser.parse_args(argv)
    try:
        payload = json.load(sys.stdin)
        result = plan_rule(
            proposal=RuleProposal.from_payload(payload),
            target_file=args.target_file,
            supersedes=args.supersedes,
        )
    except (CoreError, OSError, UnicodeError, ValueError) as exc:
        error = exc.code if isinstance(exc, CoreError) else "preview_input_unavailable"
        print(json.dumps({"status": "error", "error_code": error}), file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
