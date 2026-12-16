"""Workspace-bounded, worktree-aware, boilerplate-stripped four-host session retrospection digest."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
from typing import Any
import urllib.parse

from agent_memory_sidecar.fs_safe import (
    default_claude_home,
    default_codex_home,
    default_pi_agent_dir,
    default_state_dir,
    is_symlink_or_reparse,
    redact_secrets,
)
from agent_memory_sidecar.sync import load_sync_state

EXCERPT_LIMIT = 320
T3_BLOCK_RE = re.compile(r"<t3_code_instructions>.*?</t3_code_instructions>", re.DOTALL | re.IGNORECASE)
RUNTIME_BLOCK_RE = re.compile(r"<runtime_info>.*?</runtime_info>", re.DOTALL | re.IGNORECASE)
META_BLOCK_RE = re.compile(r"<ADDITIONAL_METADATA>.*?</ADDITIONAL_METADATA>", re.DOTALL | re.IGNORECASE)
SETTINGS_CHANGE_RE = re.compile(r"<USER_SETTINGS_CHANGE>.*?</USER_SETTINGS_CHANGE>", re.DOTALL | re.IGNORECASE)
CITATIONS_BLOCK_RE = re.compile(r"<assistant_citations>.*?</assistant_citations>", re.DOTALL | re.IGNORECASE)
T3_DELEGATE_PREFIX_RE = re.compile(r"^\[T3 Code:[^\]]+\]\s*", re.IGNORECASE)
USER_REQ_RE = re.compile(r"<user_request>(.*?)</user_request>", re.DOTALL)
SKILL_DUMP_RE = re.compile(r"(?im)^Base directory for this skill:.*?(?:\n\n|\Z)", re.DOTALL)
WS_HEADER_RE = re.compile(r"(?:Command Working Directory:|Active Workspaces:\s*-\s*)([^\n\r]+)")
CODEX_WRAPPER_PREFIXES = (
    "# agents.md instructions for ",
    "<instructions>",
    "<environment_context>",
    "<permissions instructions>",
    "<collaboration_mode>",
)
SUBAGENT_PREFIXES = (
    "[t3 code:",
    "act as the ",
    "you are an independent",
    "context handoff",
    "# clean-room",
    "independent clean-room",
)
SKILL_TAG_RE = re.compile(r"\$[a-z][a-z0-9_-]{1,}")
TEMP_SCRIPT_CLEAN_RE = re.compile(
    r"(?:临时|探针|验证|校验|渲染|同步|构建|测试|辅助|temporary|scratch|probe|ad-hoc).{0,16}(?:脚本|工具|script).{0,40}(?:已清理|已物理删除|物理删除|已清空|已删除|归零|ABSENT|EXISTS=False|deleted|removed)",
    re.IGNORECASE,
)
TEMP_SCRIPT_NAME_RE = re.compile(r"[`']([A-Za-z0-9_./-]+\.(?:py|ps1|mjs|sh))[`']")


def _is_injected_wrapper(raw: str) -> bool:
    low = raw.lstrip().lower()
    if any(low.startswith(prefix) for prefix in CODEX_WRAPPER_PREFIXES):
        return True
    return (
        low.startswith(("# agents.md instructions\n", "# agents.md instructions\r"))
        and "<instructions>" in low[:160]
    )


def _is_subagent_or_handoff(cleaned_first: str, raw_first: str = "") -> bool:
    for sample in (cleaned_first, raw_first):
        low = sample.lstrip().lower()
        if any(low.startswith(prefix) for prefix in SUBAGENT_PREFIXES):
            return True
    return "BLIND_RUN_INVALID" in (raw_first[:1200] if raw_first else cleaned_first[:1200])


def _append_dedup(items: list[str], value: str) -> None:
    if value and (not items or items[-1] != value):
        items.append(value)


def _extract_session_friction(user_turns: list[str], assistant_turns: list[str]) -> dict[str, Any]:
    overfit = 0
    incantation = 0
    opening_framing = 0
    multi_skill = 0
    stalls = 0
    for idx, u in enumerate(user_turns):
        low = u.lower()
        has_overfit = "过拟合" in u or "过度防御" in u or "overfit" in low or "over-defens" in low
        has_incantation = "第一性原理" in u or "消融原则" in u
        if idx == 0:
            if has_overfit or has_incantation:
                opening_framing += 1
        else:
            if has_overfit:
                overfit += 1
            if has_incantation:
                incantation += 1
        if len(SKILL_TAG_RE.findall(u)) >= 2:
            multi_skill += 1
        if u.strip() in ("？", "?", "？？", "??"):
            stalls += 1
    joined_asst = "\n".join(assistant_turns)
    temp_cleaned = bool(TEMP_SCRIPT_CLEAN_RE.search(joined_asst))
    scripts: list[str] = []
    if temp_cleaned:
        for fn in TEMP_SCRIPT_NAME_RE.findall(joined_asst):
            clean_fn = redact_secrets(fn)
            if clean_fn not in scripts and len(scripts) < 8:
                scripts.append(clean_fn)
    return {
        "overfit_or_defense_warnings": overfit,
        "incantation_turns": incantation,
        "opening_framing_turns": opening_framing,
        "multi_skill_tag_turns": multi_skill,
        "stall_pings": stalls,
        "temp_script_cleaned": temp_cleaned,
        "cleaned_script_names": scripts,
    }


def _norm_path(raw: str | Path) -> str:
    try:
        resolved = str(Path(raw).expanduser().resolve())
    except OSError:
        resolved = str(raw)
    resolved = resolved.replace("\\", "/").rstrip("/")
    return resolved.casefold() if os.name == "nt" else resolved


def _resolve_workspace_roots(workspace: Path) -> tuple[set[str], str | None]:
    """Resolve canonical workspace path, its Git common dir, and all Git worktrees sharing it."""
    roots = {_norm_path(workspace)}
    common_dir_norm: str | None = None
    try:
        common = subprocess.run(
            ["git", "-C", str(workspace), "rev-parse", "--git-common-dir"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
        )
        if common.returncode == 0 and common.stdout.strip():
            common_path = Path(common.stdout.strip())
            if not common_path.is_absolute():
                common_path = (workspace / common_path).resolve()
            else:
                common_path = common_path.resolve()
            common_dir_norm = _norm_path(common_path)
            if common_path.name == ".git":
                roots.add(_norm_path(common_path.parent))

        wt = subprocess.run(
            ["git", "-C", str(workspace), "worktree", "list", "--porcelain"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
        )
        if wt.returncode == 0:
            for line in wt.stdout.splitlines():
                if line.startswith("worktree "):
                    roots.add(_norm_path(line[len("worktree ") :].strip()))
    except (OSError, subprocess.TimeoutExpired):
        pass
    return roots, common_dir_norm


def _is_abs_path_str(raw: str) -> bool:
    s = raw.strip()
    if not s or "\n" in s or "\r" in s:
        return False
    return s.startswith("/") or bool(re.match(r"^[A-Za-z]:[\\/]", s))


def _git_common_dir_for_path(path_str: str) -> str | None:
    """Resolve nearest enclosing Git repository's common-dir for an existing path, if any."""
    try:
        cur = Path(path_str).expanduser()
        probe = cur if cur.is_dir() else cur.parent
        for _ in range(32):
            dot_git = probe / ".git"
            if dot_git.is_dir():
                return _norm_path(dot_git)
            if dot_git.is_file():
                txt = dot_git.read_text(encoding="utf-8", errors="replace").strip()
                if txt.startswith("gitdir:"):
                    gd = Path(txt[len("gitdir:") :].strip())
                    if not gd.is_absolute():
                        gd = (probe / gd).resolve()
                    cd_file = gd / "commondir"
                    if cd_file.is_file():
                        return _norm_path((gd / cd_file.read_text(encoding="utf-8", errors="replace").strip()).resolve())
                    return _norm_path(gd)
            if probe == probe.parent:
                break
            probe = probe.parent
    except OSError:
        return None
    return None


def _path_matches_roots(candidate: str | None, roots: set[str], common_dir_norm: str | None = None) -> bool:
    if not candidate or not _is_abs_path_str(candidate):
        return False
    norm = _norm_path(candidate)
    # Reject independent nested Git repositories whose common-dir differs from the target workspace!
    cand_common = _git_common_dir_for_path(candidate) if common_dir_norm else None
    if common_dir_norm and cand_common is not None:
        return cand_common == common_dir_norm
    for root in roots:
        if norm == root or norm.startswith(root + "/"):
            return True
    return False


def _safe_mtime(path: Path) -> float | None:
    try:
        return path.stat().st_mtime
    except OSError:
        return None


def _clean_excerpt(text: str, *, limit: int = EXCERPT_LIMIT) -> str:
    if not text:
        return ""
    m = USER_REQ_RE.search(text)
    cleaned = m.group(1) if m else text
    cleaned = T3_BLOCK_RE.sub(" ", cleaned)
    cleaned = RUNTIME_BLOCK_RE.sub(" ", cleaned)
    cleaned = META_BLOCK_RE.sub(" ", cleaned)
    cleaned = SETTINGS_CHANGE_RE.sub(" ", cleaned)
    cleaned = CITATIONS_BLOCK_RE.sub(" ", cleaned)
    cleaned = SKILL_DUMP_RE.sub(" ", cleaned)
    cleaned = re.sub(r"</?USER_REQUEST>", " ", cleaned, flags=re.IGNORECASE)
    if cleaned.lstrip().startswith("You are in a side chat beside the main thread.") and "\n\nUser message:\n" in cleaned:
        cleaned = cleaned.split("\n\nUser message:\n", 1)[1]
    cleaned = T3_DELEGATE_PREFIX_RE.sub("", cleaned.strip())
    cleaned = redact_secrets(" ".join(cleaned.split()))
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: limit - 1].rstrip() + "…"


def _extract_text(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        parts: list[str] = []
        for item in value:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and item.get("type") in (None, "text", "input_text", "output_text"):
                txt = item.get("text") or item.get("content") or ""
                if isinstance(txt, str):
                    parts.append(txt)
        return "\n".join(parts)
    if isinstance(value, dict):
        return _extract_text(value.get("text") or value.get("content") or "")
    return ""


def _mtime_iso(path: Path) -> str:
    return datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc).isoformat()


def _encode_pi_dir(path_str: str) -> str:
    trimmed = path_str.strip("/").replace(":", "").replace("/", "-").replace("\\", "-")
    return f"--{trimmed}--"


def _encode_claude_dir(path_str: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9-]", "-", path_str)
    return cleaned


def _scan_codex(
    roots: set[str],
    common_dir: str | None,
    cutoff_ts: float,
    limit: int,
    codex_home: Path,
    *,
    include_subagents: bool = False,
) -> tuple[list[dict[str, Any]], int]:
    sessions_dir = codex_home / "sessions"
    if not sessions_dir.is_dir():
        return [], 0
    candidates: list[tuple[float, Path]] = []
    for p in sessions_dir.rglob("*.jsonl"):
        mt = _safe_mtime(p)
        if mt is not None and mt >= cutoff_ts:
            candidates.append((mt, p))
    candidates.sort(key=lambda item: item[0], reverse=True)

    results: list[dict[str, Any]] = []
    filtered_subagents = 0
    for _, path in candidates:
        if len(results) >= limit:
            break
        cwd: str | None = None
        user_msgs: list[str] = []
        raw_first_user = ""
        assistant_msgs: list[str] = []
        try:
            with path.open("r", encoding="utf-8", errors="replace") as fh:
                for raw in fh:
                    if not raw.strip():
                        continue
                    try:
                        obj = json.loads(raw)
                    except json.JSONDecodeError:
                        continue
                    etype = obj.get("type")
                    payload = obj.get("payload") or {}
                    if etype == "session_meta" and isinstance(payload, dict) and not cwd:
                        cwd = payload.get("cwd")
                        if cwd and not _path_matches_roots(cwd, roots, common_dir):
                            break
                    elif etype == "response_item" and isinstance(payload, dict):
                        role = payload.get("role")
                        raw_text = _extract_text(payload.get("content"))
                        if role == "user":
                            if _is_injected_wrapper(raw_text):
                                continue
                            text = _clean_excerpt(raw_text)
                            if text:
                                if not raw_first_user:
                                    raw_first_user = raw_text
                                _append_dedup(user_msgs, text)
                        elif role == "assistant":
                            text = _clean_excerpt(raw_text)
                            if text:
                                _append_dedup(assistant_msgs, text)
                    elif etype == "event_msg" and isinstance(payload, dict):
                        if payload.get("type") == "user_message":
                            raw_text = str(payload.get("message") or "")
                            if _is_injected_wrapper(raw_text):
                                continue
                            text = _clean_excerpt(raw_text)
                            if text:
                                if not raw_first_user:
                                    raw_first_user = raw_text
                                _append_dedup(user_msgs, text)
                        elif payload.get("type") == "agent_message":
                            text = _clean_excerpt(str(payload.get("message") or ""))
                            if text:
                                _append_dedup(assistant_msgs, text)
        except OSError:
            continue
        if cwd and _path_matches_roots(cwd, roots, common_dir) and (user_msgs or assistant_msgs):
            first_req = user_msgs[0] if user_msgs else ""
            if not include_subagents and _is_subagent_or_handoff(first_req, raw_first_user):
                filtered_subagents += 1
                continue
            results.append({
                "host": "codex",
                "session_id": path.stem,
                "updated_at": _mtime_iso(path),
                "cwd": cwd,
                "first_request": first_req,
                "last_outcome": assistant_msgs[-1] if assistant_msgs else "",
                "turns": len(user_msgs),
                "_friction": _extract_session_friction(user_msgs, assistant_msgs),
            })
    return results, filtered_subagents


def _scan_pi(
    roots: set[str],
    common_dir: str | None,
    cutoff_ts: float,
    limit: int,
    pi_dir: Path,
    *,
    include_subagents: bool = False,
) -> tuple[list[dict[str, Any]], int]:
    sessions_root = pi_dir / "sessions"
    if not sessions_root.is_dir():
        return [], 0
    # Workspace-first directory filter (exact match against canonical repo + worktree roots).
    encoded_targets = {_encode_pi_dir(r).casefold() for r in roots}
    matched_files: list[tuple[float, Path]] = []
    for folder in sessions_root.iterdir():
        if not folder.is_dir():
            continue
        if folder.name.casefold() in encoded_targets:
            for p in folder.glob("*.jsonl"):
                mt = _safe_mtime(p)
                if mt is not None and mt >= cutoff_ts:
                    matched_files.append((mt, p))
    matched_files.sort(key=lambda item: item[0], reverse=True)

    results: list[dict[str, Any]] = []
    filtered_subagents = 0
    for _, path in matched_files:
        if len(results) >= limit:
            break
        nodes: dict[str, dict[str, Any]] = {}
        last_id: str | None = None
        cwd: str | None = None
        try:
            raw_lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for raw in raw_lines:
            if not raw.strip():
                continue
            try:
                obj = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if obj.get("type") == "session" and not cwd:
                cwd = obj.get("cwd")
            nid = obj.get("id")
            if isinstance(nid, str):
                nodes[nid] = obj
                last_id = nid
        if cwd and not _path_matches_roots(cwd, roots, common_dir):
            continue
        # Walk active /tree leaf -> root via parentId so abandoned branches are excluded.
        chain: list[dict[str, Any]] = []
        seen: set[str] = set()
        cur = last_id
        while cur and cur in nodes and cur not in seen:
            seen.add(cur)
            chain.append(nodes[cur])
            parent = nodes[cur].get("parentId")
            cur = parent if isinstance(parent, str) else None
        chain.reverse()

        user_msgs: list[str] = []
        raw_first_user = ""
        assistant_msgs: list[str] = []
        for node in chain:
            msg = node.get("message")
            if not isinstance(msg, dict):
                continue
            role = msg.get("role")
            raw_text = _extract_text(msg.get("content"))
            text = _clean_excerpt(raw_text)
            if role == "user" and text:
                if not raw_first_user:
                    raw_first_user = raw_text
                user_msgs.append(text)
            elif role == "assistant" and text:
                assistant_msgs.append(text)
        if user_msgs or assistant_msgs:
            first_req = user_msgs[0] if user_msgs else ""
            if not include_subagents and _is_subagent_or_handoff(first_req, raw_first_user):
                filtered_subagents += 1
                continue
            results.append({
                "host": "pi",
                "session_id": path.stem,
                "updated_at": _mtime_iso(path),
                "cwd": cwd or "",
                "first_request": first_req,
                "last_outcome": assistant_msgs[-1] if assistant_msgs else "",
                "turns": len(user_msgs),
                "_friction": _extract_session_friction(user_msgs, assistant_msgs),
            })
    return results, filtered_subagents


def _scan_claude(
    roots: set[str],
    common_dir: str | None,
    cutoff_ts: float,
    limit: int,
    claude_home: Path,
    *,
    include_subagents: bool = False,
) -> tuple[list[dict[str, Any]], int]:
    projects_root = claude_home / "projects"
    if not projects_root.is_dir():
        return [], 0
    encoded_targets = {_encode_claude_dir(r).casefold() for r in roots}
    matched_files: list[tuple[float, Path]] = []
    for folder in projects_root.iterdir():
        if not folder.is_dir():
            continue
        # Exact workspace-encoded folder match so sibling prefix repos never crowd out results.
        if folder.name.casefold() in encoded_targets:
            for p in folder.glob("*.jsonl"):
                mt = _safe_mtime(p)
                if mt is not None and mt >= cutoff_ts:
                    matched_files.append((mt, p))
    matched_files.sort(key=lambda item: item[0], reverse=True)

    results: list[dict[str, Any]] = []
    filtered_subagents = 0
    for _, path in matched_files:
        if len(results) >= limit:
            break
        cwd: str | None = None
        user_msgs: list[str] = []
        raw_first_user = ""
        assistant_msgs: list[str] = []
        try:
            for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
                if not raw.strip():
                    continue
                try:
                    obj = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                if not cwd and isinstance(obj.get("cwd"), str):
                    cwd = obj["cwd"]
                msg = obj.get("message")
                if not isinstance(msg, dict):
                    continue
                role = msg.get("role") or obj.get("type")
                raw_text = _extract_text(msg.get("content"))
                text = _clean_excerpt(raw_text)
                if role == "user" and text:
                    if not raw_first_user:
                        raw_first_user = raw_text
                    user_msgs.append(text)
                elif role == "assistant" and text:
                    assistant_msgs.append(text)
        except OSError:
            continue
        if cwd and not _path_matches_roots(cwd, roots, common_dir):
            continue
        if user_msgs or assistant_msgs:
            first_req = user_msgs[0] if user_msgs else ""
            if not include_subagents and _is_subagent_or_handoff(first_req, raw_first_user):
                filtered_subagents += 1
                continue
            results.append({
                "host": "claude",
                "session_id": path.stem,
                "updated_at": _mtime_iso(path),
                "cwd": cwd or "",
                "first_request": first_req,
                "last_outcome": assistant_msgs[-1] if assistant_msgs else "",
                "turns": len(user_msgs),
                "_friction": _extract_session_friction(user_msgs, assistant_msgs),
            })
    return results, filtered_subagents


def _discover_antigravity_brains(state: dict[str, Any]) -> list[Path]:
    dirs: list[Path] = []
    seen: set[str] = set()

    def _add(p: Path) -> None:
        if p.is_dir():
            key = _norm_path(p)
            if key not in seen:
                seen.add(key)
                dirs.append(p)

    enrolled = (state.get("targets") or {}).get("antigravity")
    if enrolled:
        base = Path(enrolled).expanduser()
        _add(base / "antigravity-acp" / "brain")
        _add(base / "brain")
    t3_root = Path.home() / ".t3" / "userdata" / "providers" / "antigravity"
    if t3_root.is_dir():
        for child in t3_root.iterdir():
            _add(child / "antigravity-acp" / "brain")
    _add(Path.home() / ".gemini" / "antigravity-cli" / "brain")
    _add(Path.home() / ".gemini" / "antigravity" / "brain")
    return dirs


def _file_uri_to_path(raw: str) -> str:
    s = (raw or "").strip()
    if not s.lower().startswith("file://"):
        return s
    parsed = urllib.parse.urlparse(s)
    path = urllib.parse.unquote(parsed.path or "")
    if re.match(r"^/[A-Za-z]:[\\/]", path):
        path = path[1:]
    if parsed.netloc and parsed.netloc.lower() != "localhost":
        path = f"//{parsed.netloc}{path}"
    return path


def _load_antigravity_summary_index(bdir: Path) -> dict[str, tuple[list[str], bool]]:
    """Read authoritative conversation -> (workspace_paths, is_subagent) from sibling conversation_summaries.db."""
    parent = bdir.parent
    db_path = parent / "conversation_summaries.db"
    if (
        is_symlink_or_reparse(bdir)
        or is_symlink_or_reparse(parent)
        or is_symlink_or_reparse(db_path)
        or not db_path.is_file()
    ):
        return {}
    base_uri = db_path.resolve().as_uri()
    con: sqlite3.Connection | None = None
    rows: list[tuple[Any, ...]] = []
    try:
        try:
            con = sqlite3.connect(f"{base_uri}?mode=ro", uri=True, timeout=0.5)
            rows = con.execute(
                "SELECT conversation_id, workspace_uris, parent_conversation_id, nesting_depth FROM conversation_summaries"
            ).fetchall()
        except sqlite3.OperationalError:
            if con is not None:
                con.close()
                con = None
            con = sqlite3.connect(f"{base_uri}?mode=ro&immutable=1", uri=True, timeout=0.5)
            try:
                rows = con.execute(
                    "SELECT conversation_id, workspace_uris, parent_conversation_id, nesting_depth FROM conversation_summaries"
                ).fetchall()
            except sqlite3.OperationalError:
                rows = con.execute("SELECT conversation_id, workspace_uris FROM conversation_summaries").fetchall()
    except (OSError, sqlite3.Error, ValueError):
        return {}
    finally:
        if con is not None:
            try:
                con.close()
            except sqlite3.Error:
                pass

    index: dict[str, tuple[list[str], bool]] = {}
    for row in rows:
        cid = str(row[0] or "").strip()
        if not cid:
            continue
        raw_uris = row[1]
        ws_paths: list[str] = []
        if isinstance(raw_uris, str) and raw_uris.strip():
            try:
                parsed_uris = json.loads(raw_uris)
            except json.JSONDecodeError:
                parsed_uris = []
            if isinstance(parsed_uris, list):
                for item in parsed_uris:
                    if isinstance(item, str):
                        candidate = _file_uri_to_path(item)
                        if _is_abs_path_str(candidate):
                            ws_paths.append(candidate)
        is_sub = False
        if len(row) >= 4:
            try:
                depth = int(row[3] or 0)
            except (TypeError, ValueError):
                depth = 0
            is_sub = bool(str(row[2] or "").strip()) or depth > 0
        index[cid] = (ws_paths, is_sub)
    return index


def _scan_antigravity(
    roots: set[str],
    common_dir: str | None,
    cutoff_ts: float,
    limit: int,
    brain_dirs: list[Path],
    *,
    include_subagents: bool = False,
) -> tuple[list[dict[str, Any]], int, int]:
    transcripts: list[tuple[float, Path, str]] = []
    summary_by_bdir: dict[str, dict[str, tuple[list[str], bool]]] = {}
    for bdir in brain_dirs:
        bkey = _norm_path(bdir)
        summary_by_bdir[bkey] = _load_antigravity_summary_index(bdir)
        for tr in bdir.glob("*/.system_generated/logs/transcript.jsonl"):
            mt = _safe_mtime(tr)
            if mt is not None and mt >= cutoff_ts:
                transcripts.append((mt, tr, bkey))
    transcripts.sort(key=lambda item: item[0], reverse=True)

    results: list[dict[str, Any]] = []
    filtered_subagents = 0
    workspace_unknown = 0
    for _, tr, bkey in transcripts:
        if len(results) >= limit:
            break
        conv_id = tr.parents[2].name
        header_ws: str | None = None
        meta = summary_by_bdir.get(bkey, {}).get(conv_id)
        if meta is not None:
            ws_paths, is_native_sub = meta
            if ws_paths:
                matched_ws = next((p for p in ws_paths if _path_matches_roots(p, roots, common_dir)), None)
                if matched_ws is None:
                    continue
                if is_native_sub and not include_subagents:
                    filtered_subagents += 1
                    continue
                header_ws = matched_ws

        full_tr = tr.with_name("transcript_full.jsonl")
        user_msgs: list[str] = []
        raw_first_user = ""
        assistant_msgs: list[str] = []
        first_user_truncated = False

        try:
            lines = tr.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue

        # Authoritative workspace header check: never infer session ownership from read_file/tool_calls paths.
        full_first_content: str | None = None
        if full_tr.is_file():
            try:
                with full_tr.open("r", encoding="utf-8", errors="replace") as fh:
                    first_line = fh.readline()
                if first_line.strip():
                    fobj = json.loads(first_line)
                    full_first_content = str(fobj.get("content") or "")
                    if header_ws is None:
                        m = WS_HEADER_RE.search(full_first_content)
                        if m:
                            header_ws = m.group(1).strip()
            except (OSError, json.JSONDecodeError):
                pass

        if header_ws is not None and not _path_matches_roots(header_ws, roots, common_dir):
            continue

        for raw in lines:
            if not raw.strip():
                continue
            try:
                obj = json.loads(raw)
            except json.JSONDecodeError:
                continue
            otype = obj.get("type")
            content = obj.get("content")

            if header_ws is None and isinstance(content, str):
                m = WS_HEADER_RE.search(content)
                if m:
                    header_ws = m.group(1).strip()
                    if not _path_matches_roots(header_ws, roots, common_dir):
                        break

            if otype == "USER_INPUT" and obj.get("source") in (None, "USER_EXPLICIT"):
                if not user_msgs and "content" in (obj.get("truncated_fields") or []) and full_first_content is not None:
                    first_user_truncated = True
                    if not raw_first_user:
                        raw_first_user = full_first_content
                elif isinstance(content, str):
                    if not raw_first_user:
                        raw_first_user = content
                    cleaned = _clean_excerpt(content)
                    if cleaned:
                        user_msgs.append(cleaned)
            elif otype == "PLANNER_RESPONSE":
                resp = obj.get("response") or obj.get("content") or obj.get("text")
                text = _clean_excerpt(_extract_text(resp)) if resp else ""
                if text:
                    assistant_msgs.append(text)

        if header_ws is None:
            workspace_unknown += 1
            continue
        if not _path_matches_roots(header_ws, roots, common_dir):
            continue

        if first_user_truncated and full_first_content is not None:
            cleaned = _clean_excerpt(full_first_content)
            if cleaned:
                user_msgs.insert(0, cleaned)

        if user_msgs or assistant_msgs:
            first_req = user_msgs[0] if user_msgs else ""
            if not include_subagents and _is_subagent_or_handoff(first_req, raw_first_user):
                filtered_subagents += 1
                continue
            results.append({
                "host": "antigravity",
                "session_id": tr.parents[2].name,
                "updated_at": _mtime_iso(tr),
                "cwd": header_ws,
                "first_request": first_req,
                "last_outcome": assistant_msgs[-1] if assistant_msgs else "",
                "turns": max(1, len(user_msgs)),
                "_friction": _extract_session_friction(user_msgs, assistant_msgs),
            })
    return results, filtered_subagents, workspace_unknown


def build_session_digest(
    *,
    workspace: Path | None = None,
    host: str = "all",
    days: int = 14,
    limit: int = 10,
    include_subagents: bool = False,
    state_dir: Path | None = None,
    codex_home: Path | None = None,
    pi_agent_dir: Path | None = None,
    claude_home: Path | None = None,
    antigravity_brain_dirs: list[Path] | None = None,
) -> dict[str, Any]:
    ws = (workspace or Path.cwd()).expanduser().resolve()
    roots, common_dir = _resolve_workspace_roots(ws)
    cutoff_ts = (datetime.now(timezone.utc) - timedelta(days=max(1, min(90, days)))).timestamp()
    cap = max(1, min(30, limit))
    state = load_sync_state(default_state_dir(state_dir))

    selected = {"codex", "pi", "claude", "antigravity"} if host == "all" else {host}
    items: list[dict[str, Any]] = []
    counts: dict[str, int] = {}
    filtered_subagents = 0
    ag_workspace_unknown = 0

    if "codex" in selected:
        found, fsub = _scan_codex(roots, common_dir, cutoff_ts, cap, default_codex_home(codex_home), include_subagents=include_subagents)
        counts["codex"] = len(found)
        filtered_subagents += fsub
        items.extend(found)
    if "pi" in selected:
        found, fsub = _scan_pi(roots, common_dir, cutoff_ts, cap, default_pi_agent_dir(pi_agent_dir), include_subagents=include_subagents)
        counts["pi"] = len(found)
        filtered_subagents += fsub
        items.extend(found)
    if "claude" in selected:
        found, fsub = _scan_claude(roots, common_dir, cutoff_ts, cap, default_claude_home(claude_home), include_subagents=include_subagents)
        counts["claude"] = len(found)
        filtered_subagents += fsub
        items.extend(found)
    if "antigravity" in selected:
        brains = antigravity_brain_dirs if antigravity_brain_dirs is not None else _discover_antigravity_brains(state)
        found, fsub, ag_unk = _scan_antigravity(roots, common_dir, cutoff_ts, cap, brains, include_subagents=include_subagents)
        counts["antigravity"] = len(found)
        filtered_subagents += fsub
        ag_workspace_unknown = ag_unk
        items.extend(found)

    items.sort(key=lambda s: s["updated_at"], reverse=True)
    items = items[:cap]

    agg_scripts: list[str] = []
    friction_signals = {
        "overfit_or_defense_warnings": 0,
        "incantation_turns": 0,
        "opening_framing_turns": 0,
        "multi_skill_tag_turns": 0,
        "stall_pings": 0,
        "temp_script_cleanups": 0,
        "cleaned_script_names": agg_scripts,
    }
    for s in items:
        fr = s.pop("_friction", None) or {}
        friction_signals["overfit_or_defense_warnings"] += int(fr.get("overfit_or_defense_warnings", 0))
        friction_signals["incantation_turns"] += int(fr.get("incantation_turns", 0))
        friction_signals["opening_framing_turns"] += int(fr.get("opening_framing_turns", 0))
        friction_signals["multi_skill_tag_turns"] += int(fr.get("multi_skill_tag_turns", 0))
        friction_signals["stall_pings"] += int(fr.get("stall_pings", 0))
        if fr.get("temp_script_cleaned"):
            friction_signals["temp_script_cleanups"] += 1
            for fn in fr.get("cleaned_script_names") or []:
                if fn not in agg_scripts and len(agg_scripts) < 8:
                    agg_scripts.append(fn)

    return {
        "workspace": str(ws),
        "matched_roots": sorted(roots),
        "days": days,
        "include_subagents": include_subagents,
        "host_counts": counts,
        "filtered_subagents": filtered_subagents,
        "antigravity_workspace_unknown": ag_workspace_unknown,
        "friction_signals": friction_signals,
        "sessions": items,
        "t3_mcp_hint": "Inside T3 Code, pair this digest with native t3_thread_search / t3_thread_list(includeSubagents=false) + t3_thread_read for authoritative project binding; never read statev2.sqlite directly.",
    }
