from __future__ import annotations

import hashlib
import json
import os
import secrets
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import __version__
from .errors import CoreError
from .file_security import (
    assert_physical_directory_chain,
    assert_physical_regular_file,
    logical_absolute,
    read_physical_regular_bytes,
)

SKILL_NAME = "lly-memory"
LEGACY_SKILL_NAME = "agent-memory"
OWNER_REPOSITORY = "lly-personal/agent-memory-sidecar"
CLI_ENTRY = "scripts/agent-memory.py"
RECEIPT_FILE = "source.json"


@dataclass(frozen=True)
class SkillPlan:
    path: Path
    action: str
    canonical_sha256: str
    installed_sha256: str | None

    def to_dict(self) -> dict[str, str | None]:
        return {
            "path": str(self.path),
            "action": self.action,
            "canonical_sha256": f"sha256:{self.canonical_sha256}",
            "installed_sha256": f"sha256:{self.installed_sha256}" if self.installed_sha256 else None,
        }


@dataclass(frozen=True)
class SkillSnapshot:
    path: Path
    existed: bool
    backup_root: Path
    backup_path: Path


def default_shared_skill_root() -> Path:
    configured = os.environ.get("AGENT_MEMORY_SKILL_ROOT")
    return logical_absolute(configured if configured else Path.home() / ".agents" / "skills")


def default_claude_skill_root() -> Path:
    configured = os.environ.get("CLAUDE_CONFIG_DIR")
    claude_home = logical_absolute(configured if configured else Path.home() / ".claude")
    return claude_home / "skills"


def default_user_skill_root() -> Path:
    """Primary four-host shared skill root (~/.agents/skills)."""
    return default_shared_skill_root()


def canonical_skill_markdown() -> str:
    return f"""---
name: lly-memory
description: "Four-host on-demand collaboration memory router and bounded AGENTS.md rule publisher across Codex, Antigravity/T3, Pi, and Claude Code. Activate ONLY when the user explicitly asks to: (1) retrospect recent sessions and distill reusable lessons/anti-patterns to their canonical owners, (2) map an unfamiliar repository's core flow and boundaries, or (3) list, plan, consolidate, apply, revoke, or sync collaboration rules. Stay completely silent on ordinary coding or Git tasks."
metadata:
  version: {__version__}
---

# Agent Memory (`lly-memory`)

`AGENTS.md` is the **only** must-apply behavior authority. Keep `0 ms` / `0 B` overhead on ordinary tasks; never run unsolicited background scans or mutate instructions without explicit foreground user confirmation.

## Self-Contained Entrypoint

Resolve `<skill-dir>` from the loaded path of this `SKILL.md` and `<python>` from an observed Python 3.11+ interpreter on this host (PowerShell: `& "<python>"`). Run from the active project directory with `-B -S` so zero bytecode is written and no external `PYTHONPATH` or `site-packages` is needed:

```text
"<python>" -B -S "<skill-dir>/scripts/agent-memory.py" <rule|digest|doctor> ...
```

For cross-workstation four-host `origin/main` synchronization or workstation setup, run the installed `agent-memory sync` / `agent-memory setup` CLI.

## Route by User Intent

| Intent | Action |
| :--- | :--- |
| **1. Retrospect Sessions & Distill Lessons (`Retro`)** | 1. In T3 Code, call `t3_thread_search` / `t3_thread_list` + `t3_thread_read` for current-project threads (never read `statev2.sqlite` directly).<br>2. Run `"<python>" -B -S "<skill-dir>/scripts/agent-memory.py" digest --workspace "<project-root>" --days 14 --limit 10` to gather secret-redacted Codex, Pi (active `/tree` branch), Claude, and Antigravity session excerpts strictly inside `<project-root>`.<br>3. Check `rule list` and existing owners, then classify **both effective patterns and falsified anti-patterns** via the **Six-Outcome Owner Router** below before proposing any edit. |
| **2. Map Repository Panorama (`Inspect`)** | Read entrypoints (`README.md`, `AGENTS.md`, `docs/specs/` or public interfaces) read-only. Present a concise causal map: **real scenario / pain point → core request/data flow → physical guardrails & failure boundaries**. Fold file/line tables into `<details>` unless requested directly. |
| **3. List / Add / Consolidate / Revoke Rules (`Rule`)** | Follow the **Locked Diff & `8,192 B` Rule Workflow** below. |
| **4. Sync Global Rules Across Hosts (`Sync`)** | Run `agent-memory sync --dry-run`, inspect host actions and `plan_hash`, confirm with the user, then run `agent-memory sync --apply --plan-hash <hash>`. |

## Six-Outcome Owner Router (Anti-Bloat Gate)

Route every candidate lesson to the **lowest-cost authoritative owner** that enforces it deterministically:

1. **`already_covered`** — Existing charter, project `AGENTS.md`, or skill already covers the behavior: cite the exact file/line and **write nothing**.
2. **`no_persistent_owner`** — One-off task context or transient incident: solve in place and **write nothing**.
3. **`deterministic_script_or_test`** — Checkable invariant, lint, or regression trap: encode as a unit test or gate script in the target repo (`0 B` prompt cost).
4. **`project_agents_or_adr`** — Repo-specific architecture, build, or release constraint: route to `<project>/AGENTS.md` or `<project>/docs/decisions/` ADR.
5. **`on_demand_personal_skill`** — Domain/workflow procedure or domain anti-pattern (e.g. UI craft, maintenance, blind review): update that skill's `SKILL.md` / `references/` (`0 B` daily cost when uninvoked).
6. **`global_managed_rule_block`** — Cross-project, high-frequency collaboration boundary (`<= 1,024 B` single rule, `<= 8,192 B` total block): prefer `consolidate` / `replace` over appending; proceed to `rule plan`.

## Locked Diff & `8,192 B` Rule Workflow

1. **Inspect existing rules**: Run `"<python>" -B -S "<skill-dir>/scripts/agent-memory.py" rule list`.
2. **Preview read-only (`rule plan`)**:
   - Seven-field JSON for add/replace/consolidate: `trigger`, `action`, `skip_boundary`, `scope` (`project` | `global`), `why`, `evidence`, `instruction_target` (`project_agents` | `global_agents`). Only `rule_<12hex>` and `When / Do / Skip` persist.
   - Run `rule plan --from-json <json-or-file> [--supersedes <rule_id>]...` or `rule plan --revoke <rule_id>`.
   - Verify `status == "ready"`, inspect `budget_bar` (`x / 8,192 B`), `diff`, `replaced_rules` (never drop an existing `Skip` or boundary silently!), and capture `plan_hash`. If `blocked` (e.g. `instruction_capacity_exceeded` or `antigravity_rule_size_exceeded`), stop without writing.
3. **Require one explicit foreground confirmation**:
   - Show the concise Unified Diff and `x / 8,192 B` budget bar to the user (in T3 Code, use native `ask_question` when appropriate; otherwise wait for the user's explicit reply in chat). Only skip an extra round-trip when that exact Unified Diff and `8,192 B` budget bar were already displayed in this session and explicitly confirmed by the user.
4. **Apply under lock & verify readback**:
   - Run `rule apply --from-json <json-or-file> --plan-hash <plan_hash> [--supersedes <id>]...` or `rule revoke <rule_id> --plan-hash <plan_hash>`.
   - Read back `rule list`. For `global` rules (`publication_required=true`), local canonical `global/AGENTS.md` and all enrolled local host projections (including Antigravity `01/02` `<= 24 KB` split) update atomically together; commit/push the private canonical Git repo separately when authorized, and report **local deployment**, **Git publication**, and **future-session adoption** as distinct facts.
"""


def canonical_openai_yaml() -> str:
    return (
        "interface:\n"
        "  display_name: Agent Memory\n"
        "  short_description: Distill cross-host session lessons to canonical owners and publish bounded AGENTS.md rules.\n"
    )


def build_skill_files() -> dict[str, str]:
    return {
        "SKILL.md": canonical_skill_markdown(),
        "agents/openai.yaml": canonical_openai_yaml(),
        CLI_ENTRY: (
            "import sys\n"
            "from pathlib import Path\n"
            "sys.dont_write_bytecode = True\n"
            "sys.path.insert(0, str(Path(__file__).resolve().parent))\n"
            "from agent_memory_sidecar.cli import main\n"
            "raise SystemExit(main(daily_only=True))\n"
        ),
        **{
            f"scripts/agent_memory_sidecar/{path.name}": path.read_text(encoding="utf-8")
            for path in sorted(Path(__file__).parent.glob("*.py"))
        },
    }


def build_source_receipt(
    files: dict[str, str] | None = None,
    *,
    source_commit: str | None = None,
    release_tag: str | None = None,
) -> str:
    rendered = files or build_skill_files()
    tracked = {
        rel: hashlib.sha256(rendered[rel].encode("utf-8")).hexdigest()
        for rel in ("SKILL.md", "agents/openai.yaml")
    }
    doc: dict[str, Any] = {
        "repository": OWNER_REPOSITORY,
        "skill": SKILL_NAME,
        "skill_version": __version__,
        "source_subtree": f"skills/{SKILL_NAME}",
        "files": tracked,
    }
    if source_commit:
        doc["source_commit"] = source_commit
    if release_tag:
        doc["release_tag"] = release_tag
    return json.dumps(doc, ensure_ascii=False, indent=2) + "\n"


def skill_package_sha256(files: dict[str, str] | None = None) -> str:
    digest = hashlib.sha256()
    for relative, content in sorted((files or build_skill_files()).items()):
        if relative == RECEIPT_FILE:
            continue
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        digest.update(content.encode("utf-8"))
        digest.update(b"\0")
    return digest.hexdigest()


def _create_staging_dir(parent: Path, *, prefix: str) -> Path:
    """Create a sibling staging directory inheriting parent ACLs/umask (Windows CodexSandboxUsers safe)."""
    for _ in range(64):
        candidate = parent / f"{prefix}{secrets.token_hex(8)}"
        try:
            os.mkdir(candidate)
            return candidate
        except FileExistsError:
            continue
    raise CoreError("skill_target_unsafe", "Skill staging directory cannot be created exclusively", path=str(parent))


def _assert_skill_directory_chain(path: Path, *, allow_missing_tail: bool) -> os.stat_result | None:
    return assert_physical_directory_chain(
        path,
        allow_missing_tail=allow_missing_tail,
        missing_code="skill_target_unsafe",
        unsafe_code="skill_target_unsafe",
        missing_message="Skill directory is missing",
        unsafe_message="Skill directory contains a filesystem alias",
        unavailable_message="Skill directory metadata is unavailable",
    )


def _physical_skill_directory_exists(path: Path) -> bool:
    logical = logical_absolute(path)
    _assert_skill_directory_chain(logical.parent, allow_missing_tail=True)
    return _assert_skill_directory_chain(logical, allow_missing_tail=True) is not None


def _skill_tree_files(path: Path) -> list[Path]:
    _assert_skill_directory_chain(path, allow_missing_tail=False)
    files: list[Path] = []

    def failed(exc: OSError) -> None:
        raise CoreError("skill_target_unsafe", "Skill tree cannot be enumerated safely", path=str(path)) from exc

    for current_raw, directory_names, file_names in os.walk(path, topdown=True, onerror=failed, followlinks=False):
        current = Path(current_raw)
        _assert_skill_directory_chain(current, allow_missing_tail=False)
        for name in sorted(directory_names):
            _assert_skill_directory_chain(current / name, allow_missing_tail=False)
        for name in sorted(file_names):
            item = current / name
            assert_physical_regular_file(
                item,
                allow_missing=False,
                allow_missing_parent=False,
                missing_code="skill_target_unsafe",
                unsafe_code="skill_target_unsafe",
                unsafe_message="Skill tree contains an unsafe file",
                unavailable_message="Skill file metadata is unavailable",
            )
            files.append(item)
    return files


def looks_like_sidecar_skill(path: Path) -> bool:
    logical = logical_absolute(path)
    try:
        if _assert_skill_directory_chain(logical.parent, allow_missing_tail=True) is None:
            return False
        if not _physical_skill_directory_exists(logical):
            return False
        existed, data = read_physical_regular_bytes(
            logical / CLI_ENTRY,
            allow_missing_parent=True,
            unsafe_code="skill_target_unsafe",
        )
        if not existed:
            return False
        text = data.decode("utf-8", errors="ignore")
        return "agent_memory_sidecar.cli" in text and "daily_only=True" in text
    except CoreError:
        return False


def installed_skill_sha256(path: Path) -> str | None:
    logical = logical_absolute(path)
    if _assert_skill_directory_chain(logical.parent, allow_missing_tail=True) is None:
        return None
    if not _physical_skill_directory_exists(logical):
        return None
    expected = build_skill_files()
    values: dict[str, str] = {}
    for relative in expected:
        existed, data = read_physical_regular_bytes(
            logical / relative,
            allow_missing_parent=True,
            unsafe_code="skill_target_unsafe",
            unsafe_message="Skill tree contains an unsafe file",
            unavailable_message="Skill file cannot be read",
        )
        if not existed:
            return None
        try:
            values[relative] = data.decode("utf-8")
        except UnicodeDecodeError:
            return None
    actual_rel = {item.relative_to(logical).as_posix() for item in _skill_tree_files(logical)}
    if actual_rel - {RECEIPT_FILE} != set(expected):
        return None
    if RECEIPT_FILE in actual_rel:
        existed_rcp, rcp_bytes = read_physical_regular_bytes(
            logical / RECEIPT_FILE,
            allow_missing_parent=True,
            unsafe_code="skill_target_unsafe",
        )
        if not existed_rcp:
            return None
        try:
            rcp = json.loads(rcp_bytes.decode("utf-8"))
            if not isinstance(rcp, dict) or rcp.get("skill") != SKILL_NAME:
                return None
        except (UnicodeDecodeError, json.JSONDecodeError):
            return None
    return skill_package_sha256(values)


def plan_skill_install(*, root: Path | None = None, skill_name: str = SKILL_NAME) -> SkillPlan:
    skill_root = logical_absolute(root or default_user_skill_root())
    _assert_skill_directory_chain(skill_root, allow_missing_tail=True)
    target = skill_root / skill_name
    canonical = skill_package_sha256()
    installed = installed_skill_sha256(target)
    return SkillPlan(
        path=target,
        action="noop" if installed == canonical else "install",
        canonical_sha256=canonical,
        installed_sha256=installed,
    )


def snapshot_skill(*, root: Path | None = None, skill_name: str = SKILL_NAME) -> SkillSnapshot:
    path = logical_absolute(root or default_user_skill_root()) / skill_name
    path.parent.mkdir(parents=True, exist_ok=True)
    _assert_skill_directory_chain(path.parent, allow_missing_tail=False)
    backup_root = _create_staging_dir(path.parent, prefix=f".{skill_name}.setup-snapshot.")
    backup_path = backup_root / skill_name
    existed = _physical_skill_directory_exists(path)
    if existed:
        shutil.copytree(path, backup_path, symlinks=True)
    return SkillSnapshot(path, existed, backup_root, backup_path)


def stage_legacy_skill_removal(path: Path) -> SkillSnapshot:
    logical = logical_absolute(path)
    if _assert_skill_directory_chain(logical.parent, allow_missing_tail=True) is None:
        return SkillSnapshot(logical, False, logical.parent / f".{logical.name}.none", logical)
    backup_root = _create_staging_dir(logical.parent, prefix=f".{logical.name}.legacy-migration.")
    backup_path = backup_root / logical.name
    if not _physical_skill_directory_exists(logical):
        return SkillSnapshot(logical, False, backup_root, backup_path)
    snapshot = SkillSnapshot(logical, True, backup_root, backup_path)
    try:
        os.replace(logical, backup_path)
    except BaseException:
        discard_skill_snapshot(snapshot)
        raise
    return snapshot


def restore_skill(snapshot: SkillSnapshot) -> None:
    if snapshot.backup_root.exists() or snapshot.existed:
        if _physical_skill_directory_exists(snapshot.path):
            shutil.rmtree(snapshot.path)
        if snapshot.existed and _physical_skill_directory_exists(snapshot.backup_path):
            os.replace(snapshot.backup_path, snapshot.path)
        discard_skill_snapshot(snapshot)


def discard_skill_snapshot(snapshot: SkillSnapshot) -> None:
    if snapshot.backup_root.exists() and _physical_skill_directory_exists(snapshot.backup_root):
        shutil.rmtree(snapshot.backup_root, ignore_errors=True)


def install_skill(
    *,
    root: Path | None = None,
    source_commit: str | None = None,
    release_tag: str | None = None,
) -> SkillPlan:
    plan = plan_skill_install(root=root)
    files = build_skill_files()
    receipt_text = build_source_receipt(files, source_commit=source_commit, release_tag=release_tag)
    plan.path.parent.mkdir(parents=True, exist_ok=True)
    _assert_skill_directory_chain(plan.path.parent, allow_missing_tail=False)

    if plan.action == "noop" and (plan.path / RECEIPT_FILE).is_file():
        if source_commit is None:
            return plan
        try:
            cur_rcp = json.loads((plan.path / RECEIPT_FILE).read_text(encoding="utf-8"))
            if cur_rcp.get("source_commit") == source_commit and cur_rcp.get("release_tag") == release_tag:
                return plan
        except (OSError, json.JSONDecodeError):
            pass

    backup = plan.path.parent / f".{SKILL_NAME}.previous"
    if _physical_skill_directory_exists(backup):
        if _physical_skill_directory_exists(plan.path):
            shutil.rmtree(backup)
        else:
            os.replace(backup, plan.path)
    stage: Path | None = _create_staging_dir(plan.path.parent, prefix=f".{SKILL_NAME}.")
    installed_new = False
    try:
        all_files = {**files, RECEIPT_FILE: receipt_text}
        for relative, content in all_files.items():
            assert stage is not None
            destination = stage / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            with destination.open("w", encoding="utf-8", newline="\n") as handle:
                handle.write(content)
                handle.flush()
                os.fsync(handle.fileno())
        if _physical_skill_directory_exists(plan.path):
            os.replace(plan.path, backup)
        assert stage is not None
        os.replace(stage, plan.path)
        stage = None
        installed_new = True
        if installed_skill_sha256(plan.path) != plan.canonical_sha256:
            raise RuntimeError("installed lly-memory Skill checksum mismatch")
        if _physical_skill_directory_exists(backup):
            shutil.rmtree(backup)
        return plan_skill_install(root=root)
    except BaseException:
        if installed_new and _physical_skill_directory_exists(plan.path):
            shutil.rmtree(plan.path)
        if _physical_skill_directory_exists(backup) and not _physical_skill_directory_exists(plan.path):
            os.replace(backup, plan.path)
        raise
    finally:
        if stage is not None and _physical_skill_directory_exists(stage):
            shutil.rmtree(stage, ignore_errors=True)
