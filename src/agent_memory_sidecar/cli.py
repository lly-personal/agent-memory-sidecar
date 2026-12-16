"""Unified CLI for Agent Memory Sidecar v4."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any

from agent_memory_sidecar import __version__
from agent_memory_sidecar.digest import build_session_digest
from agent_memory_sidecar.errors import CoreError
from agent_memory_sidecar.rules import apply_rule, audit_rules, list_rules, plan_rule
from agent_memory_sidecar.setup import run_doctor, setup_workstation
from agent_memory_sidecar.sync import sync_instructions

RESULT_CONTRACT = "agent_memory_result_v1"


def _format_human(operation: str, data: dict[str, Any]) -> str:
    if operation == "rule.list":
        lines = [f"{data['target']} ({data['target_file']}): {data['count']} rules · {data['budget_bar']}"]
        for r in data["rules"]:
            tag = " [legacy-hash]" if r["legacy_hash_id"] else ""
            lines.append(f"  - {r['rule_id']}{tag} ({r['bytes']} B): {r['when']} -> {r['do']}")
        return "\n".join(lines)
    if operation in ("rule.plan", "rule.apply", "rule.revoke"):
        lines = [f"[{data.get('status')}] {data.get('operation')} {data.get('rule_id')} -> {data.get('target_file')}"]
        lines.append(f"Budget: {data.get('budget_bar')}")
        if data.get("plan_hash"):
            lines.append(f"Plan hash: {data['plan_hash']}")
        if data.get("diff"):
            lines.append(data["diff"].rstrip())
        if data.get("projected_hosts"):
            lines.append(f"Projected hosts: {', '.join(sorted(data['projected_hosts']))}")
        return "\n".join(lines)
    if operation == "audit":
        lines = []
        for rep in data.get("reports", []):
            if not rep.get("exists"):
                lines.append(f"{rep['target']}: missing ({rep['target_file']})")
                continue
            lines.append(
                f"{rep['target']} ({rep['rule_count']} rules · {rep['budget_bar']} · "
                f"charter {rep['charter_bytes']:,} B · total {rep['total_bytes']:,} B)"
            )
            if rep.get("antigravity_shards"):
                s = rep["antigravity_shards"]
                lines.append(f"  Antigravity shards: 01={s['01-global-charter.md']:,} B, 02={s['02-confirmed-rules.md']:,} B (limit 24,000 B)")
            for f in rep.get("findings", []):
                lines.append(f"  [{f['severity']}] {f['kind']}: {json.dumps(f, ensure_ascii=False)}")
        return "\n".join(lines)
    if operation == "sync":
        lines = [f"sync ({data['mode']}) source={data.get('editable_source_root') or '-'} commit={(data.get('source_commit') or '-')[:12]}"]
        for h, info in data.get("hosts", {}).items():
            lines.append(f"  - {h}: {info['action']}")
        return "\n".join(lines)
    if operation == "digest":
        counts = ", ".join(f"{k}={v}" for k, v in sorted(data.get("host_counts", {}).items()))
        extras: list[str] = []
        if data.get("filtered_subagents"):
            extras.append(f"filtered_subagents={data['filtered_subagents']}")
        if data.get("antigravity_workspace_unknown"):
            extras.append(f"ag_workspace_unknown={data['antigravity_workspace_unknown']}")
        suffix = f" · {', '.join(extras)}" if extras else ""
        lines = [f"digest workspace={data['workspace']} ({counts}{suffix})"]
        for s in data.get("sessions", []):
            lines.append(f"  [{s['host']}] {s['updated_at'][:16]} | {s['first_request'][:120]}")
        fr = data.get("friction_signals") or {}
        if any(
            fr.get(k)
            for k in (
                "overfit_or_defense_warnings",
                "incantation_turns",
                "opening_framing_turns",
                "multi_skill_tag_turns",
                "stall_pings",
                "temp_script_cleanups",
            )
        ):
            parts = [
                f"overfit_warn={fr.get('overfit_or_defense_warnings', 0)}",
                f"incantation={fr.get('incantation_turns', 0)}",
                f"multi_skill={fr.get('multi_skill_tag_turns', 0)}",
                f"stalls={fr.get('stall_pings', 0)}",
                f"temp_script_cleanups={fr.get('temp_script_cleanups', 0)}",
            ]
            if fr.get("opening_framing_turns"):
                parts.append(f"opening_framing={fr.get('opening_framing_turns', 0)}")
            lines.append(f"  friction_signals: {', '.join(parts)}")
            if fr.get("cleaned_script_names"):
                lines.append(f"  cleaned_scripts: {', '.join(fr['cleaned_script_names'])}")
        return "\n".join(lines)
    if operation == "doctor":
        lines = [f"doctor v{data['version']} healthy={data['healthy']} source={data.get('editable_source_root')}"]
        for h, info in data.get("hosts", {}).items():
            lines.append(f"  - {h}: {'ok' if info['in_sync'] else 'DRIFT'}")
        for i in data.get("issues", []):
            lines.append(f"  [{i['severity']}] {i['kind']}")
        return "\n".join(lines)
    return json.dumps(data, ensure_ascii=False, indent=2)


def _add_common_flags(p: argparse.ArgumentParser) -> None:
    p.add_argument("--format", choices=("json", "human"), default="json")
    p.add_argument("--state-dir", type=Path, default=None)


def _add_rule_input_flags(p: argparse.ArgumentParser) -> None:
    p.add_argument("--from-json", default=None)
    p.add_argument("--id", dest="rule_id", default=None)
    p.add_argument("--when", default=None)
    p.add_argument("--do", default=None)
    p.add_argument("--skip", default=None)
    p.add_argument("--scope", choices=("project", "global"), default=None)
    p.add_argument("--supersedes", action="append", default=[])
    p.add_argument("--target", choices=("project_agents", "global_agents"), default=None)
    p.add_argument("--target-file", type=Path, default=None)
    p.add_argument("--cwd", type=Path, default=None)


def _add_sync_flags(p: argparse.ArgumentParser) -> None:
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--apply", action="store_true")
    p.add_argument("--plan-hash", default=None)
    p.add_argument("--source", default=None)
    p.add_argument("--from-local", action="store_true")
    p.add_argument("--codex-home", type=Path, default=None)
    p.add_argument("--pi-agent-dir", type=Path, default=None)
    p.add_argument("--claude-home", type=Path, default=None)
    p.add_argument("--antigravity-home", type=Path, default=None)
    p.add_argument("--adopt-existing", action="append", default=[])
    p.add_argument("--unenroll-claude", action="store_true")
    p.add_argument("--unenroll-antigravity", action="store_true")
    _add_common_flags(p)


def build_parser(*, daily_only: bool = False) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="agent-memory", description="Agent Memory Sidecar v4 CLI.")
    parser.add_argument("--version", action="version", version=f"agent-memory-sidecar {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    # rule
    rule_p = sub.add_parser("rule", help="List, plan, apply, or revoke bounded AGENTS.md rules.")
    rule_sub = rule_p.add_subparsers(dest="rule_cmd", required=True)

    rl = rule_sub.add_parser("list", help="List active confirmed rules and capacity.")
    rl.add_argument("--target", choices=("project_agents", "global_agents"), default="project_agents")
    rl.add_argument("--target-file", type=Path, default=None)
    rl.add_argument("--cwd", type=Path, default=None)
    _add_common_flags(rl)

    for alias in ("plan", "preview"):
        rp = rule_sub.add_parser(alias, help="Preview read-only Unified Diff and 8 KiB budget.")
        _add_rule_input_flags(rp)
        rp.add_argument("--revoke", dest="revoke_id", default=None)
        _add_common_flags(rp)

    for alias in ("apply", "deploy"):
        ra = rule_sub.add_parser(alias, help="Apply confirmed rule change under exclusive lock.")
        _add_rule_input_flags(ra)
        ra.add_argument("--yes", action="store_true")
        ra.add_argument("--plan-hash", default=None)
        _add_common_flags(ra)

    rr = rule_sub.add_parser("revoke", help="Revoke one confirmed rule by id.")
    rr.add_argument("rule_id")
    rr.add_argument("--scope", choices=("project", "global"), default=None)
    rr.add_argument("--target", choices=("project_agents", "global_agents"), default=None)
    rr.add_argument("--target-file", type=Path, default=None)
    rr.add_argument("--cwd", type=Path, default=None)
    rr.add_argument("--yes", action="store_true")
    rr.add_argument("--plan-hash", default=None)
    _add_common_flags(rr)

    # audit
    au = sub.add_parser("audit", help="Read-only anti-bloat, headroom, and cross-reference audit.")
    au.add_argument("--target", choices=("global_agents", "project_agents", "all"), default="global_agents")
    au.add_argument("--target-file", type=Path, default=None)
    au.add_argument("--cwd", type=Path, default=None)
    _add_common_flags(au)

    # digest
    dg = sub.add_parser("digest", help="Workspace-bounded, worktree-aware four-host session digest.")
    dg.add_argument("--workspace", "--cwd", dest="workspace", type=Path, default=None)
    dg.add_argument("--host", choices=("all", "codex", "pi", "claude", "antigravity"), default="all")
    dg.add_argument("--days", type=int, default=14)
    dg.add_argument("--limit", type=int, default=10)
    dg.add_argument("--include-subagents", action="store_true", help="Include delegated subagent, blind-review, and context-handoff sessions.")
    _add_common_flags(dg)

    # doctor
    doc = sub.add_parser("doctor", help="Fast read-only health check.")
    _add_common_flags(doc)

    if not daily_only:
        sy = sub.add_parser("sync", help="Synchronize global/AGENTS.md across enrolled hosts.")
        _add_sync_flags(sy)

        ins = sub.add_parser("instructions", help="Compatibility namespace for `sync`.")
        ins_sub = ins.add_subparsers(dest="ins_cmd", required=True)
        _add_sync_flags(ins_sub.add_parser("sync", help="Alias for `agent-memory sync`."))

        se = sub.add_parser("setup", help="Install single-source lly-memory skill and bind global rules source.")
        se.add_argument("--apply", action="store_true")
        se.add_argument("--global-rules-source", default=None)
        se.add_argument("--rebind-global-rules-source", action="store_true")
        se.add_argument("--prune-legacy-cache", action="store_true")
        _add_common_flags(se)

    return parser


def _dispatch(args: argparse.Namespace) -> tuple[str, dict[str, Any]]:
    cmd = args.command
    if cmd == "rule":
        rc = args.rule_cmd
        if rc == "list":
            return "rule.list", list_rules(target=args.target, target_file=args.target_file, cwd=args.cwd, state_dir=args.state_dir)
        if rc in ("plan", "preview"):
            return "rule.plan", plan_rule(
                from_json=args.from_json, rule_id=args.rule_id, when=args.when, do=args.do, skip=args.skip,
                scope=args.scope, revoke_id=args.revoke_id, supersedes=args.supersedes,
                target=args.target, target_file=args.target_file, cwd=args.cwd, state_dir=args.state_dir,
            )
        if rc in ("apply", "deploy"):
            return "rule.apply", apply_rule(
                from_json=args.from_json, rule_id=args.rule_id, when=args.when, do=args.do, skip=args.skip,
                scope=args.scope, supersedes=args.supersedes, yes=args.yes, plan_hash=args.plan_hash,
                target=args.target, target_file=args.target_file, cwd=args.cwd, state_dir=args.state_dir,
            )
        if rc == "revoke":
            return "rule.revoke", apply_rule(
                revoke_id=args.rule_id, scope=args.scope, yes=args.yes, plan_hash=args.plan_hash,
                target=args.target, target_file=args.target_file, cwd=args.cwd, state_dir=args.state_dir,
            )
    if cmd == "audit":
        return "audit", audit_rules(target=args.target, target_file=args.target_file, cwd=args.cwd, state_dir=args.state_dir)
    if cmd == "digest":
        return "digest", build_session_digest(
            workspace=args.workspace,
            host=args.host,
            days=args.days,
            limit=args.limit,
            include_subagents=args.include_subagents,
            state_dir=args.state_dir,
        )
    if cmd == "doctor":
        return "doctor", run_doctor(state_dir=args.state_dir)
    if cmd in ("sync", "instructions"):
        return "sync", sync_instructions(
            apply=args.apply, plan_hash=args.plan_hash, source=args.source, from_local=args.from_local,
            codex_home=args.codex_home, pi_agent_dir=args.pi_agent_dir, claude_home=args.claude_home,
            antigravity_home=args.antigravity_home, state_dir=args.state_dir,
            adopt_existing=args.adopt_existing, unenroll_claude=args.unenroll_claude,
            unenroll_antigravity=args.unenroll_antigravity,
        )
    if cmd == "setup":
        return "setup", setup_workstation(
            apply=args.apply, global_rules_source=args.global_rules_source,
            rebind_global_rules_source=args.rebind_global_rules_source,
            prune_legacy_cache=args.prune_legacy_cache, state_dir=args.state_dir,
        )
    raise CoreError("invalid_request", f"Unsupported command: {cmd}")


def main(argv: list[str] | None = None, *, daily_only: bool = False) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except OSError:
                pass
    parser = build_parser(daily_only=daily_only)
    args = parser.parse_args(argv)
    fmt = getattr(args, "format", "json")
    try:
        operation, data = _dispatch(args)
        status = "ok"
        if operation == "doctor" and not data.get("healthy", True):
            status = "error"
        if fmt == "human":
            print(_format_human(operation, data))
        else:
            print(json.dumps({
                "contract_version": RESULT_CONTRACT,
                "version": __version__,
                "operation": operation,
                "status": status,
                "data": data,
            }, ensure_ascii=False, separators=(",", ":")))
        return 0 if status == "ok" else 1
    except CoreError as exc:
        if fmt == "human":
            print(f"[{exc.code}] {exc.message}", file=sys.stderr)
        else:
            payload: dict[str, Any] = {
                "contract_version": RESULT_CONTRACT,
                "version": __version__,
                "status": "error",
                "error": {"code": exc.code, "message": exc.message},
            }
            if exc.detail is not None:
                payload["error"]["detail"] = exc.detail
            print(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), file=sys.stderr)
        return 1
