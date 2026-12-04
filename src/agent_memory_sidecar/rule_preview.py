from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any, Callable, Sequence

from .errors import CoreError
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


def _projection(
    planner: Callable[[], FilePlan], *, before_bytes: int
) -> dict[str, Any]:
    try:
        plan = planner()
    except CoreError as exc:
        projected = exc.details.get("projected_bytes")
        return {
            "status": "blocked",
            "operation": "blocked",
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
    return {
        "status": "noop" if plan.action == "noop" else "ready",
        "operation": plan.action,
        "projected_bytes": projected,
        "target_after_sha256": hashlib.sha256(plan.after).hexdigest(),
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
) -> dict[str, Any]:
    """Read-only rule plan with Unified Diff, 8 KiB budget bar, and replaced clauses."""
    snapshot = read_document(
        path=target_file,
        target=proposal.instruction_target,
        shadowed=_nonempty(target_file.with_name("AGENTS.override.md")),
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
        ),
    }


def plan_revoke(
    *,
    rule_id: str,
    target_file: Path,
    target: InstructionTarget,
) -> dict[str, Any]:
    """Read-only revocation plan with Unified Diff and budget bar."""
    safe = validate_rule_id(rule_id)
    snapshot: DocumentSnapshot = read_document(
        path=target_file,
        target=target,
        shadowed=_nonempty(target_file.with_name("AGENTS.override.md")),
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
        **_projection(_build, before_bytes=snapshot.managed_block_bytes),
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
