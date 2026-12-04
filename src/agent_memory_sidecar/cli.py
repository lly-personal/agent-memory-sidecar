from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Callable, Sequence

from .codex_integration import doctor, setup, store_path
from .database import CoreDatabase
from .errors import CoreError
from .file_security import logical_absolute
from .identity import resolve_identity
from .instructions import InstructionRepository
from .proposal import RuleProposal
from .rule_preview import plan_revoke as preview_revoke_file
from .rule_preview import plan_rule as preview_rule_file
from .rule_service import RuleService, list_instruction_rules
from .runtime_selftest import run as run_runtime_self_test


RESULT_CONTRACT = "agent_memory_result_v1"


class ResultParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        if message.startswith("argument {sync,rule,setup,doctor}: invalid choice:"):
            message = "unknown command; expected sync, rule, setup, or doctor"
        elif message.startswith("argument {rule,doctor}: invalid choice:"):
            message = "unknown command; expected rule or doctor"
        raise CoreError("invalid_request", message)


def main(argv: Sequence[str] | None = None, *, daily_only: bool = False) -> int:
    _configure_stdio()
    operation = "unknown"
    scope: str | None = None
    target: str | None = None
    output_format = "json"
    try:
        raw_argv = list(argv) if argv is not None else sys.argv[1:]
        if "--format" in raw_argv:
            idx = raw_argv.index("--format")
            if idx + 1 < len(raw_argv) and raw_argv[idx + 1] in {"json", "human"}:
                output_format = raw_argv[idx + 1]
        parser = build_parser(daily_only=daily_only)
        args = parser.parse_args(raw_argv)
        output_format = getattr(args, "format", output_format) or "json"
        operation = str(args.operation)
        result = args.func(args)
        if isinstance(result, _OperationResult):
            scope = result.scope
            target = result.target
            data = result.data
        else:
            data = result
        envelope = _result(
            operation=operation,
            status="ok",
            scope=scope,
            target=target,
            data=data,
        )
        if output_format == "human":
            print(_format_human(envelope))
        else:
            print(json.dumps(envelope, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    except CoreError as exc:
        envelope = _result(
            operation=operation,
            status="error",
            scope=scope,
            target=target,
            data=None,
            error=exc.to_dict(),
        )
        if output_format == "human":
            print(f"[ERROR:{exc.code}] {exc.message}")
        else:
            print(json.dumps(envelope, ensure_ascii=False, indent=2, sort_keys=True))
        return 1
    except Exception as exc:
        error = CoreError(
            "internal_error",
            "Agent Memory failed without completing the operation",
            exception_type=type(exc).__name__,
        )
        envelope = _result(
            operation=operation,
            status="error",
            scope=scope,
            target=target,
            data=None,
            error=error.to_dict(),
        )
        if output_format == "human":
            print(f"[ERROR:{error.code}] {error.message}")
        else:
            print(json.dumps(envelope, ensure_ascii=False, indent=2, sort_keys=True))
        return 1


def _add_sync_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--source", type=Path)
    parser.add_argument("--codex-home", type=Path)
    parser.add_argument("--pi-agent-dir", type=Path)
    parser.add_argument("--claude-home", type=Path)
    parser.add_argument("--antigravity-home", type=Path)
    parser.add_argument(
        "--unenroll-claude",
        action="store_true",
        help="Preview or apply removal of the exact managed Claude projection and enrollment.",
    )
    parser.add_argument(
        "--unenroll-antigravity",
        action="store_true",
        help="Preview or apply removal of the exact managed Antigravity projection and enrollment.",
    )
    parser.add_argument("--state-dir", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="Preview without modifying host files (default).")
    mode.add_argument("--apply", action="store_true", help="Apply the verified plan_hash to enrolled hosts.")
    parser.add_argument("--plan-hash")
    parser.add_argument(
        "--adopt-existing",
        action="append",
        metavar="HOST=SHA256",
        help="First enrollment only: bind an explicitly reviewed existing document hash.",
    )
    parser.add_argument("--format", choices=("json", "human"), default=argparse.SUPPRESS)


def build_parser(*, daily_only: bool = False) -> argparse.ArgumentParser:
    parser = ResultParser(
        prog="agent-memory",
        description="Publish authorized collaboration rules and synchronize four-host global instructions.",
    )
    parser.add_argument("--store", help="Core Store path; defaults to the Codex user Store.")
    parser.add_argument("--cwd", help="Primary project directory used for scope resolution.")
    parser.add_argument("--format", choices=("json", "human"), default="json", help="Output format (default: json).")
    commands = parser.add_subparsers(
        dest="command",
        required=True,
        metavar="{rule,doctor}" if daily_only else "{sync,rule,setup,doctor}",
    )

    if not daily_only:
        sync_cmd = commands.add_parser("sync", help="Preview or apply four-host global instruction sync.")
        _add_sync_arguments(sync_cmd)
        _bind(sync_cmd, "sync", cmd_instruction_sync)

        # Compatibility alias for existing callers (e.g. lly-maintain)
        instructions = commands.add_parser("instructions", help=argparse.SUPPRESS)
        instruction_commands = instructions.add_subparsers(dest="instruction_command", required=True)
        legacy_sync = instruction_commands.add_parser("sync", help="Alias for top-level sync.")
        _add_sync_arguments(legacy_sync)
        _bind(legacy_sync, "instructions.sync", cmd_instruction_sync)

    rule = commands.add_parser("rule", help="List, plan, apply, or revoke collaboration rules.")
    rule_commands = rule.add_subparsers(dest="rule_command", required=True)

    rule_list = rule_commands.add_parser("list", help="List actual instruction rules and budget usage.")
    rule_list.add_argument("--target", choices=("global_agents", "project_agents"))
    rule_list.add_argument("--format", choices=("json", "human"), default=argparse.SUPPRESS)
    _bind(rule_list, "rule.list", cmd_rule_list)

    for cmd_name, op_name, help_text in (
        ("plan", "rule.plan", "Read-only Unified Diff and 8 KiB budget preview for an add/edit/revoke."),
        ("preview", "rule.preview", argparse.SUPPRESS),
    ):
        rp = rule_commands.add_parser(cmd_name, help=help_text)
        source_group = rp.add_mutually_exclusive_group(required=True)
        source_group.add_argument("--from-json", help="7-field rule JSON object, file path, or '-'.")
        source_group.add_argument("--revoke", metavar="RULE_ID", help="Preview revoking an existing rule.")
        rp.add_argument("--target-file", type=Path, help="Optional explicit AGENTS.md path; auto-resolved if omitted.")
        rp.add_argument("--supersedes", action="append", help="Existing rule_id(s) replaced by this revision.")
        rp.add_argument("--format", choices=("json", "human"), default=argparse.SUPPRESS)
        _bind(rp, op_name, cmd_rule_plan)

    for cmd_name, op_name, help_text in (
        ("apply", "rule.apply", "Apply one authorized rule revision."),
        ("deploy", "rule.deploy", argparse.SUPPRESS),
    ):
        ra = rule_commands.add_parser(cmd_name, help=help_text)
        ra.add_argument("--from-json", required=True)
        ra.add_argument("--approval-ref", required=True)
        ra.add_argument("--supersedes", action="append")
        ra.add_argument("--format", choices=("json", "human"), default=argparse.SUPPRESS)
        _bind(ra, op_name, cmd_rule_apply)

    rule_revoke = rule_commands.add_parser("revoke", help="Revoke one deployed rule.")
    rule_revoke.add_argument("rule_id")
    rule_revoke.add_argument("--approval-ref", required=True)
    rule_revoke.add_argument("--format", choices=("json", "human"), default=argparse.SUPPRESS)
    _bind(rule_revoke, "rule.revoke", cmd_rule_revoke)

    if not daily_only:
        setup_parser = commands.add_parser("setup", help="Preview or install the immutable Codex runtime.")
        setup_parser.add_argument("--apply", action="store_true")
        setup_parser.add_argument("--global-rules-source")
        setup_parser.add_argument(
            "--rebind-global-rules-source",
            action="store_true",
            help="Explicitly migrate an existing drift-free global binding to the selected source.",
        )
        setup_parser.add_argument("--format", choices=("json", "human"), default=argparse.SUPPRESS)
        _bind(setup_parser, "setup", cmd_setup)

    doctor_parser = commands.add_parser("doctor", help="Verify Core Store and Codex integration.")
    doctor_parser.add_argument("--format", choices=("json", "human"), default=argparse.SUPPRESS)
    _bind(doctor_parser, "doctor", cmd_doctor)

    if not daily_only:
        maintenance = commands.add_parser("maintenance", help=argparse.SUPPRESS)
        maintenance_commands = maintenance.add_subparsers(dest="maintenance_command", required=True)
        self_test = maintenance_commands.add_parser("self-test", help=argparse.SUPPRESS)
        self_test.add_argument("--store", dest="self_test_store", required=True)
        _bind(self_test, "maintenance.self-test", cmd_self_test)

    visible = {"rule", "doctor"} if daily_only else {"sync", "rule", "setup", "doctor"}
    commands._choices_actions[:] = [  # type: ignore[attr-defined]
        item for item in commands._choices_actions if getattr(item, "dest", None) in visible  # type: ignore[attr-defined]
    ]
    return parser


class _OperationResult:
    def __init__(
        self,
        *,
        data: dict[str, Any],
        scope: str | None = None,
        target: str | None = None,
    ) -> None:
        self.data = data
        self.scope = scope
        self.target = target


def cmd_rule_list(args: argparse.Namespace) -> _OperationResult:
    identity = resolve_identity(args.cwd)
    try:
        with CoreDatabase(_store(args), read_only=True) as db:
            data = RuleService(db=db, identity=identity).list(target=args.target)
    except CoreError as exc:
        if exc.code != "store_permission_denied":
            raise
        data = list_instruction_rules(
            identity=identity,
            target=args.target,
            pending_count=None,
            pending_status="store_access_restricted",
        )
    return _OperationResult(data=data)


def cmd_rule_plan(args: argparse.Namespace) -> _OperationResult:
    identity = resolve_identity(args.cwd)
    repo = InstructionRepository()
    if args.revoke:
        if args.supersedes:
            raise CoreError("invalid_request", "--supersedes cannot be combined with --revoke")
        view = repo.find_rule(rule_id=args.revoke, identity=identity)
        target_file = args.target_file or view.path
        data = preview_revoke_file(rule_id=args.revoke, target_file=target_file, target=view.rule.target)
        scope = "global" if view.rule.target == "global_agents" else "project"
        return _OperationResult(data=data, scope=scope, target=view.rule.target)
    proposal = _proposal(args.from_json)
    target_file = args.target_file or repo.target_path(target=proposal.instruction_target, identity=identity)
    data = preview_rule_file(proposal=proposal, target_file=target_file, supersedes=args.supersedes)
    return _OperationResult(data=data, scope=proposal.scope, target=proposal.instruction_target)


def cmd_rule_apply(args: argparse.Namespace) -> _OperationResult:
    identity = resolve_identity(args.cwd)
    proposal = _proposal(args.from_json)
    with CoreDatabase(_store(args)) as db:
        result = RuleService(db=db, identity=identity).apply(
            proposal=proposal,
            approval_ref=args.approval_ref,
            supersedes=args.supersedes,
        )
    return _OperationResult(data=result.to_dict(), scope=proposal.scope, target=proposal.instruction_target)


def cmd_rule_revoke(args: argparse.Namespace) -> _OperationResult:
    identity = resolve_identity(args.cwd)
    with CoreDatabase(_store(args)) as db:
        result = RuleService(db=db, identity=identity).revoke(
            rule_id=args.rule_id,
            approval_ref=args.approval_ref,
        )
    scope = "global" if result.rule.target == "global_agents" else "project"
    return _OperationResult(data=result.to_dict(), scope=scope, target=result.rule.target)


def cmd_instruction_sync(args: argparse.Namespace) -> dict[str, Any]:
    from .instruction_sync import synchronize, unenroll_antigravity, unenroll_claude

    if args.unenroll_claude and args.unenroll_antigravity:
        raise CoreError("invalid_request", "Cannot combine Claude and Antigravity exit options")
    if args.unenroll_claude:
        if any((args.source, args.codex_home, args.pi_agent_dir, args.antigravity_home, args.adopt_existing)):
            raise CoreError("invalid_request", "Claude exit cannot be combined with source, other host, or adoption options")
        return unenroll_claude(
            claude_home=args.claude_home,
            state_dir=args.state_dir,
            apply=args.apply,
            plan_hash=args.plan_hash,
        )
    if args.unenroll_antigravity:
        if any((args.source, args.codex_home, args.pi_agent_dir, args.claude_home, args.adopt_existing)):
            raise CoreError("invalid_request", "Antigravity exit cannot be combined with source, other host, or adoption options")
        return unenroll_antigravity(
            antigravity_home=args.antigravity_home,
            state_dir=args.state_dir,
            apply=args.apply,
            plan_hash=args.plan_hash,
        )
    return synchronize(
        source=args.source,
        codex_home=args.codex_home,
        pi_agent_dir=args.pi_agent_dir,
        claude_home=args.claude_home,
        antigravity_home=args.antigravity_home,
        state_dir=args.state_dir,
        apply=args.apply,
        plan_hash=args.plan_hash,
        adopt_existing=args.adopt_existing,
    )


def cmd_setup(args: argparse.Namespace) -> _OperationResult:
    identity = resolve_identity(args.cwd)
    return _OperationResult(
        data=setup(
            apply=args.apply,
            identity=identity,
            global_rules_source=args.global_rules_source,
            allow_global_source_rebind=args.rebind_global_rules_source,
        )
    )


def cmd_doctor(args: argparse.Namespace) -> _OperationResult:
    report = doctor(identity=resolve_identity(args.cwd))
    if report["status"] != "ok":
        raise CoreError("doctor_failed", "Core Store or Codex integration is not ready", report=report)
    return _OperationResult(data=report)


def cmd_self_test(args: argparse.Namespace) -> _OperationResult:
    return _OperationResult(data=run_runtime_self_test(store_path=Path(args.self_test_store)))


def _format_human(envelope: dict[str, Any]) -> str:
    op = str(envelope.get("operation") or "")
    data = envelope.get("data") or {}
    lines: list[str] = []
    if op == "rule.list":
        for target in data.get("targets", []):
            lines.append(
                f"{target['instruction_target']} ({target['rule_count']} rules): {target.get('budget_bar', '')} — {target['path']}"
            )
        for rule in data.get("rules", []):
            lines.append(f"  - {rule['id']} [{rule['user_scope']} / {rule['user_status']}]: {rule['action']}")
        return "\n".join(lines) or "No confirmed rules."
    if op in {"rule.plan", "rule.preview"}:
        lines.append(f"Plan: {data.get('operation')} ({data.get('status')}) -> {data.get('target_path')}")
        lines.append(f"Budget: {data.get('budget_bar', '')}")
        if data.get("error_code"):
            lines.append(f"Blocked: {data['error_code']} — {data.get('error_message', '')}")
        if data.get("replaced_rules"):
            lines.append("Replaced rules:")
            for old in data["replaced_rules"]:
                lines.append(f"  - {old['id']}: When={old['trigger']} | Do={old['action']} | Skip={old['skip_boundary']}")
        if data.get("diff"):
            lines.append("")
            lines.append(str(data["diff"]).rstrip("\n"))
        return "\n".join(lines)
    if op in {"rule.apply", "rule.deploy", "rule.revoke"}:
        rule = data.get("rule") or {}
        lines.append(f"{data.get('action')}: {rule.get('id')} ({data.get('user_status')})")
        lines.append(f"Budget: {data.get('budget_bar', '')}")
        if data.get("publication_required"):
            lines.append("Note: local target updated immediately; commit & push canonical Git source to propagate to other hosts.")
        if data.get("diff"):
            lines.append("")
            lines.append(str(data["diff"]).rstrip("\n"))
        return "\n".join(lines)
    if op in {"sync", "instructions.sync"}:
        lines.append(f"Sync status: {data.get('status')} (commit={str(data.get('source_commit', ''))[:12]})")
        for host in data.get("hosts", []):
            lines.append(f"  - {host['host']}: {host['action']}")
        if data.get("plan_hash") and not data.get("applied"):
            lines.append(f"Plan hash: {data['plan_hash']}")
        return "\n".join(lines)
    return json.dumps(envelope, ensure_ascii=False, indent=2, sort_keys=True)


def _bind(parser: argparse.ArgumentParser, operation: str, func: Callable[[argparse.Namespace], Any]) -> None:
    parser.set_defaults(operation=operation, func=func)


def _store(args: argparse.Namespace) -> Path:
    value = getattr(args, "store", None)
    return logical_absolute(value) if value else store_path()


def _proposal(value: str) -> RuleProposal:
    return RuleProposal.from_payload(_json_payload(value))


def _json_payload(value: str) -> dict[str, Any]:
    stripped = str(value).lstrip()
    if value == "-":
        raw = sys.stdin.read()
    elif stripped.startswith("{"):
        raw = value
    else:
        path = Path(value).expanduser()
        if not path.exists():
            raise CoreError("invalid_request", "--from-json must be a JSON object or existing file")
        raw = path.read_text(encoding="utf-8")
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise CoreError("invalid_proposal", "proposal is not valid JSON", line=exc.lineno, column=exc.colno) from exc
    if not isinstance(payload, dict):
        raise CoreError("invalid_request", "--from-json must contain a JSON object")
    return payload


def _result(
    *,
    operation: str,
    status: str,
    scope: str | None,
    target: str | None,
    data: Any,
    error: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "contract_version": RESULT_CONTRACT,
        "operation": operation,
        "status": status,
        "scope": scope,
        "target": target,
        "data": data,
        "error": error,
    }


def _configure_stdio() -> None:
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            reconfigure(encoding="utf-8", errors="strict" if stream is sys.stdin else "replace")
