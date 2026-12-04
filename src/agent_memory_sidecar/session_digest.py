"""Workspace-bounded, secret-redacted local session retrospection across four hosts."""
from __future__ import annotations

import json
import os
import re
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .errors import CoreError
from .file_security import logical_absolute

DIGEST_CONTRACT = "agent_memory_session_digest_v1"
MAX_FILE_BYTES = 32 * 1024 * 1024
MAX_EXCERPT_CHARS = 320
MAX_TURNS_PER_SESSION = 10

_SECRET_PATTERNS = (
    re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{20,}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{16,}\b"),
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{8,}"),
    re.compile(r"://[^/\s:@]+:[^/\s@]+@"),
    re.compile(
        r"(?i)(?:['\"])?(?:api[_-]?key|access[_-]?token|secret[_-]?key|auth[_-]?token|client[_-]?secret|password|passwd|secret|token)(?:['\"])?\s*[:=]\s*(?:['\"][^'\"]+['\"]|[^\s,'\"\}]+)"
    ),
)
_USER_REQ_RE = re.compile(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", re.DOTALL)
_USER_INFO_RE = re.compile(r"<user_information>\s*(.*?)\s*</user_information>", re.DOTALL)
_AG_CWD_RE = re.compile(r"Command Working Directory:\s*([^\r\n<]+)")
_AG_WS_BLOCK_RE = re.compile(r"Active Workspaces:\s*((?:\r?\n-\s*[^\r\n<]+)+)")


def redact_secrets(text: str) -> str:
    cleaned = text
    for pat in _SECRET_PATTERNS:
        cleaned = pat.sub("[REDACTED]", cleaned)
    return cleaned


def _compact_excerpt(text: str, *, limit: int = MAX_EXCERPT_CHARS) -> str:
    collapsed = " ".join(redact_secrets(text).split())
    if len(collapsed) <= limit:
        return collapsed
    return collapsed[: limit - 1].rstrip() + "…"


def _norm_dir(path: Path | str) -> str:
    try:
        resolved = Path(path).expanduser().resolve(strict=False)
    except OSError:
        resolved = logical_absolute(path)
    return os.path.normcase(str(resolved)).rstrip("\\/")


def workspace_matches(candidate_cwd: str | Path | None, target_workspace: Path) -> bool:
    if not candidate_cwd:
        return False
    cand = _norm_dir(candidate_cwd)
    base = _norm_dir(target_workspace)
    if not cand or not base:
        return False
    if cand == base:
        return True
    sep = "\\" if os.name == "nt" else "/"
    return cand.startswith(base + sep) or cand.replace("\\", "/").startswith(base.replace("\\", "/") + "/")


def _extract_text_blocks(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                kind = item.get("type")
                if kind in {"text", "input_text", "output_text"} and isinstance(item.get("text"), str):
                    parts.append(item["text"])
        return "\n".join(p for p in parts if p.strip())
    return ""


def _clean_user_text(raw: str) -> str:
    m = _USER_REQ_RE.search(raw)
    if m:
        return m.group(1).strip()
    if "<CONTEXT_SUMMARY>" in raw or "<SYSTEM_MESSAGE>" in raw:
        return ""
    return raw.strip()


def _iter_recent_files(root: Path, pattern: str, *, cutoff_ts: float, max_scan: int = 120) -> list[Path]:
    if not root.is_dir() or root.is_symlink():
        return []
    found: list[tuple[float, Path]] = []
    try:
        for item in root.rglob(pattern):
            if item.is_symlink() or not item.is_file():
                continue
            try:
                st = item.stat()
            except OSError:
                continue
            if st.st_mtime < cutoff_ts or st.st_size <= 0 or st.st_size > MAX_FILE_BYTES:
                continue
            found.append((st.st_mtime, item))
    except OSError:
        return []
    found.sort(key=lambda pair: pair[0], reverse=True)
    return [p for _, p in found[:max_scan]]


def _parse_codex_session(path: Path, workspace: Path) -> dict[str, Any] | None:
    current_cwd: str | None = None
    matched_cwd: str | None = None
    session_id = path.stem
    started_at: str | None = None
    turns: list[dict[str, str]] = []
    try:
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if not line.startswith("{"):
                    continue
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    continue
                etype = obj.get("type")
                payload = obj.get("payload") if isinstance(obj.get("payload"), dict) else {}
                if etype == "session_meta":
                    if isinstance(payload.get("cwd"), str) and payload["cwd"].strip():
                        current_cwd = payload["cwd"].strip()
                        if workspace_matches(current_cwd, workspace):
                            matched_cwd = current_cwd
                    session_id = str(payload.get("id") or session_id)
                    started_at = str(payload.get("timestamp") or obj.get("timestamp") or "") or started_at
                elif etype == "turn_context":
                    if isinstance(payload.get("cwd"), str) and payload["cwd"].strip():
                        current_cwd = payload["cwd"].strip()
                        if workspace_matches(current_cwd, workspace):
                            matched_cwd = current_cwd
                elif etype == "event_msg" and payload.get("type") == "user_message":
                    if not workspace_matches(current_cwd, workspace):
                        continue
                    msg = _clean_user_text(str(payload.get("message") or ""))
                    if msg:
                        turns.append({"role": "user", "excerpt": _compact_excerpt(msg)})
                elif etype == "response_item" and payload.get("type") == "message":
                    if not workspace_matches(current_cwd, workspace):
                        continue
                    role = payload.get("role")
                    if role == "assistant":
                        txt = _extract_text_blocks(payload.get("content")).strip()
                        if txt:
                            turns.append({"role": "assistant", "excerpt": _compact_excerpt(txt)})
    except OSError:
        return None
    if not matched_cwd or not turns:
        return None
    return {
        "host": "codex",
        "session_id": session_id,
        "updated_at": datetime.fromtimestamp(path.stat().st_mtime, tz=UTC).isoformat(),
        "started_at": started_at,
        "cwd": str(logical_absolute(matched_cwd)),
        "turns": _trim_turns(turns),
    }


def _parse_pi_session(path: Path, workspace: Path) -> dict[str, Any] | None:
    session_cwd: str | None = None
    session_id = path.stem
    started_at: str | None = None
    nodes: dict[str, dict[str, Any]] = {}
    last_id: str | None = None
    ordered_no_id: list[dict[str, Any]] = []
    try:
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if not line.startswith("{"):
                    continue
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if obj.get("type") == "session":
                    session_cwd = obj.get("cwd")
                    session_id = str(obj.get("id") or session_id)
                    started_at = str(obj.get("timestamp") or "") or None
                    if not workspace_matches(session_cwd, workspace):
                        return None
                    continue
                nid = obj.get("id")
                if isinstance(nid, str) and nid:
                    nodes[nid] = obj
                    last_id = nid
                else:
                    ordered_no_id.append(obj)
    except OSError:
        return None
    if not workspace_matches(session_cwd, workspace):
        return None

    # Reconstruct active /tree leaf-to-root chain from true EOF leaf so abandoned branches are skipped
    active_entries: list[dict[str, Any]] = []
    abandoned_count = 0
    if last_id and nodes:
        chain_ids: list[str] = []
        seen: set[str] = set()
        cur: str | None = last_id
        while cur and cur in nodes and cur not in seen:
            seen.add(cur)
            chain_ids.append(cur)
            parent = nodes[cur].get("parentId")
            cur = parent if isinstance(parent, str) else None
        chain_ids.reverse()
        active_entries = [nodes[cid] for cid in chain_ids]
        abandoned_count = max(0, len(nodes) - len(chain_ids))
    else:
        active_entries = ordered_no_id

    turns: list[dict[str, str]] = []
    for entry in active_entries:
        if entry.get("type") != "message":
            continue
        msg = entry.get("message") if isinstance(entry.get("message"), dict) else entry
        role = msg.get("role")
        if role in {"user", "assistant"}:
            txt = _extract_text_blocks(msg.get("content")).strip()
            if role == "user":
                txt = _clean_user_text(txt)
            if txt:
                turns.append({"role": str(role), "excerpt": _compact_excerpt(txt)})
    if not turns:
        return None
    return {
        "host": "pi",
        "session_id": session_id,
        "updated_at": datetime.fromtimestamp(path.stat().st_mtime, tz=UTC).isoformat(),
        "started_at": started_at,
        "cwd": str(logical_absolute(session_cwd)) if session_cwd else str(workspace),
        "abandoned_branch_entries_skipped": abandoned_count,
        "turns": _trim_turns(turns),
    }


def _parse_claude_session(path: Path, workspace: Path) -> dict[str, Any] | None:
    current_cwd: str | None = None
    matched_cwd: str | None = None
    session_id = path.stem
    started_at: str | None = None
    turns: list[dict[str, str]] = []
    try:
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if not line.startswith("{"):
                    continue
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    continue
                rec_cwd = obj.get("cwd")
                if isinstance(rec_cwd, str) and rec_cwd.strip():
                    current_cwd = rec_cwd.strip()
                    if workspace_matches(current_cwd, workspace):
                        matched_cwd = current_cwd
                if not started_at and isinstance(obj.get("timestamp"), str):
                    started_at = obj["timestamp"]
                if isinstance(obj.get("sessionId"), str):
                    session_id = obj["sessionId"]
                if not workspace_matches(current_cwd, workspace):
                    continue
                rtype = obj.get("type")
                msg = obj.get("message") if isinstance(obj.get("message"), dict) else {}
                if rtype in {"user", "assistant"}:
                    txt = _extract_text_blocks(msg.get("content")).strip()
                    if rtype == "user":
                        txt = _clean_user_text(txt)
                    if txt:
                        turns.append({"role": rtype, "excerpt": _compact_excerpt(txt)})
    except OSError:
        return None
    if not matched_cwd or not turns:
        return None
    return {
        "host": "claude",
        "session_id": session_id,
        "updated_at": datetime.fromtimestamp(path.stat().st_mtime, tz=UTC).isoformat(),
        "started_at": started_at,
        "cwd": str(logical_absolute(matched_cwd)),
        "turns": _trim_turns(turns),
    }


def _antigravity_record_workspace(obj: dict[str, Any]) -> tuple[bool, str | None]:
    """Return (has_workspace_declaration, single_authoritative_cwd_or_None_if_ambiguous)."""
    meta = obj.get("metadata") if isinstance(obj.get("metadata"), dict) else {}
    for src in (obj, meta):
        val = src.get("cwd")
        if isinstance(val, str) and val.strip():
            return True, val.strip()

    raw_content = obj.get("content")
    info_block: str | None = None
    if isinstance(raw_content, str):
        m_info = _USER_INFO_RE.search(raw_content)
        if m_info:
            info_block = m_info.group(1)
            m_cwd = _AG_CWD_RE.search(info_block)
            if m_cwd and m_cwd.group(1).strip():
                return True, m_cwd.group(1).strip()

    pool: list[str] = []
    for src in (obj, meta):
        for key in ("workspace", "workspaceRoot"):
            val = src.get(key)
            if isinstance(val, str) and val.strip():
                pool.append(val.strip())
    ws_list = meta.get("workspaces")
    if isinstance(ws_list, list):
        pool.extend(x.strip() for x in ws_list if isinstance(x, str) and x.strip())
    if info_block is not None:
        m_ws = _AG_WS_BLOCK_RE.search(info_block)
        if m_ws:
            for item in m_ws.group(1).splitlines():
                stripped = item.strip()
                if stripped.startswith("-") and stripped[1:].strip():
                    pool.append(stripped[1:].strip())
    if not pool:
        return False, None
    unique_norms = {_norm_dir(p): p for p in pool}
    if len(unique_norms) == 1:
        return True, next(iter(unique_norms.values()))
    return True, None


def _parse_antigravity_transcript(path: Path, workspace: Path) -> dict[str, Any] | None:
    session_id = path.parents[2].name if len(path.parents) >= 3 else path.stem
    current_known = False
    current_matches = False
    ever_matched = False
    matched_cwd: str | None = None
    turns: list[dict[str, str]] = []
    try:
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if not line.lstrip().startswith("{"):
                    continue
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(obj, dict):
                    continue
                has_decl, single_ws = _antigravity_record_workspace(obj)
                if has_decl:
                    current_known = True
                    if single_ws is not None and workspace_matches(single_ws, workspace):
                        current_matches = True
                        ever_matched = True
                        matched_cwd = single_ws
                    else:
                        current_matches = False
                if not (current_known and current_matches):
                    continue
                role = str(obj.get("role") or obj.get("type") or "").lower()
                text_val = _extract_text_blocks(obj.get("content") or obj.get("text") or obj.get("parts") or "")
                if not text_val and isinstance(obj.get("message"), str):
                    text_val = obj["message"]
                if "user" in role and text_val:
                    cleaned = _clean_user_text(text_val)
                    if cleaned:
                        turns.append({"role": "user", "excerpt": _compact_excerpt(cleaned)})
                elif ("model" in role or "assistant" in role or "planner_response" in role) and text_val:
                    turns.append({"role": "assistant", "excerpt": _compact_excerpt(text_val)})
    except OSError:
        return None
    if not ever_matched or not turns:
        return None
    return {
        "host": "antigravity",
        "session_id": session_id,
        "updated_at": datetime.fromtimestamp(path.stat().st_mtime, tz=UTC).isoformat(),
        "started_at": None,
        "cwd": str(logical_absolute(matched_cwd)) if matched_cwd else str(workspace),
        "turns": _trim_turns(turns),
    }


def _trim_turns(turns: list[dict[str, str]]) -> list[dict[str, str]]:
    if len(turns) <= MAX_TURNS_PER_SESSION:
        return turns
    head = turns[:2]
    tail = turns[-(MAX_TURNS_PER_SESSION - 2) :]
    return [*head, *tail]


def collect_session_digest(
    *,
    workspace: Path | str,
    host: str = "all",
    days: int = 14,
    limit: int = 10,
    codex_home: Path | None = None,
    pi_agent_dir: Path | None = None,
    claude_home: Path | None = None,
    antigravity_roots: list[Path] | None = None,
) -> dict[str, Any]:
    if host not in {"all", "codex", "pi", "claude", "antigravity"}:
        raise CoreError("invalid_request", "host must be all, codex, pi, claude, or antigravity")
    if not 1 <= days <= 90:
        raise CoreError("invalid_request", "--days must be between 1 and 90")
    if not 1 <= limit <= 30:
        raise CoreError("invalid_request", "--limit must be between 1 and 30")

    target_ws = logical_absolute(workspace)
    cutoff_ts = time.time() - (days * 86400)
    home = Path.home()
    c_home = logical_absolute(codex_home or os.environ.get("CODEX_HOME") or (home / ".codex"))
    p_home = logical_absolute(pi_agent_dir or os.environ.get("PI_CODING_AGENT_DIR") or (home / ".pi" / "agent"))
    cl_home = logical_absolute(claude_home or os.environ.get("CLAUDE_CONFIG_DIR") or (home / ".claude"))

    if antigravity_roots is not None:
        ag_brain_roots = [logical_absolute(r) for r in antigravity_roots]
    else:
        env_ag = os.environ.get("AGENT_MEMORY_ANTIGRAVITY_BRAIN_DIR")
        ag_brain_roots = [
            logical_absolute(env_ag) if env_ag else (home / ".gemini" / "antigravity" / "brain")
        ]

    sessions: list[dict[str, Any]] = []
    selected_hosts = {host} if host != "all" else {"codex", "pi", "claude", "antigravity"}

    if "codex" in selected_hosts:
        for f in _iter_recent_files(c_home / "sessions", "*.jsonl", cutoff_ts=cutoff_ts):
            parsed = _parse_codex_session(f, target_ws)
            if parsed:
                sessions.append(parsed)

    if "pi" in selected_hosts:
        for f in _iter_recent_files(p_home / "sessions", "*.jsonl", cutoff_ts=cutoff_ts):
            parsed = _parse_pi_session(f, target_ws)
            if parsed:
                sessions.append(parsed)

    if "claude" in selected_hosts:
        for f in _iter_recent_files(cl_home / "projects", "*.jsonl", cutoff_ts=cutoff_ts):
            parsed = _parse_claude_session(f, target_ws)
            if parsed:
                sessions.append(parsed)

    if "antigravity" in selected_hosts:
        for root in ag_brain_roots:
            for f in _iter_recent_files(root, "transcript.jsonl", cutoff_ts=cutoff_ts, max_scan=60):
                parsed = _parse_antigravity_transcript(f, target_ws)
                if parsed:
                    sessions.append(parsed)

    sessions.sort(key=lambda item: str(item.get("updated_at") or ""), reverse=True)
    capped = sessions[:limit]
    return {
        "contract_version": DIGEST_CONTRACT,
        "workspace": str(target_ws),
        "days": days,
        "limit": limit,
        "matched_count": len(sessions),
        "returned_count": len(capped),
        "t3_native_threads": "When running inside T3 Code, pair this digest with official MCP tools `t3_thread_search` / `t3_thread_list` / `t3_thread_read` rather than reading statev2.sqlite.",
        "six_outcome_router": [
            "already_covered",
            "no_persistent_owner",
            "deterministic_script_or_test",
            "project_agents_or_adr",
            "on_demand_personal_skill",
            "global_managed_rule_block",
        ],
        "sessions": capped,
    }
