from __future__ import annotations

import hashlib
import os
import secrets
import shutil
import stat
from dataclasses import dataclass
from pathlib import Path

from .errors import CoreError
from .file_security import (
    assert_physical_directory_chain,
    assert_physical_regular_file,
    logical_absolute,
    read_physical_regular_bytes,
)


SKILL_NAME = "agent-memory"
CLI_ENTRY = "scripts/agent-memory.py"
CLI_COMMAND = '"<python>" -B -S "<skill-dir>/scripts/agent-memory.py"'
DAILY_SKILL_EXCLUDED_MODULES = frozenset({"instruction_sync.py"})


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
            "installed_sha256": (
                f"sha256:{self.installed_sha256}"
                if self.installed_sha256
                else None
            ),
        }


@dataclass(frozen=True)
class SkillSnapshot:
    path: Path
    existed: bool
    backup_root: Path
    backup_path: Path


def default_user_skill_root() -> Path:
    configured = os.environ.get("CODEX_HOME")
    codex_home = logical_absolute(configured if configured else Path.home() / ".codex")
    return codex_home / "skills"


def legacy_shared_skill_root() -> Path:
    return logical_absolute(Path.home() / ".agents" / "skills")


def skill_tree_sha256(path: Path) -> str | None:
    logical = logical_absolute(path)
    if _assert_skill_directory_chain(logical.parent, allow_missing_tail=True) is None:
        return None
    if not _physical_skill_directory_exists(logical):
        return None
    values: dict[str, str] = {}
    for item in _skill_tree_files(logical):
        existed, data = read_physical_regular_bytes(
            item,
            allow_missing_parent=False,
            unsafe_code="skill_target_unsafe",
            unsafe_message="Skill tree contains an unsafe file",
            unavailable_message="Skill file cannot be read",
        )
        if not existed:
            return None
        try:
            values[item.relative_to(logical).as_posix()] = data.decode("utf-8")
        except UnicodeDecodeError:
            return None
    return skill_package_sha256(values)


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


def _create_staging_dir(parent: Path, *, prefix: str) -> Path:
    """Create a sibling staging directory inheriting parent ACLs/umask.

    Avoids ``tempfile.mkdtemp()`` because Python 3.12+ applies a protected
    owner-only DACL on Windows that strips inherited ``CodexSandboxUsers`` read
    permissions when swapped into ``$CODEX_HOME/skills/agent-memory``.
    """
    for _ in range(64):
        candidate = parent / f"{prefix}{secrets.token_hex(8)}"
        try:
            os.mkdir(candidate)
            return candidate
        except FileExistsError:
            continue
    raise CoreError(
        "skill_target_unsafe",
        "Skill staging directory cannot be created exclusively",
        path=str(parent),
    )


def stage_legacy_skill_removal(path: Path) -> SkillSnapshot:
    logical = logical_absolute(path)
    _assert_skill_directory_chain(logical.parent, allow_missing_tail=False)
    if not _physical_skill_directory_exists(logical):
        backup_root = _create_staging_dir(
            logical.parent,
            prefix=f".{SKILL_NAME}.legacy-migration.",
        )
        return SkillSnapshot(logical, False, backup_root, backup_root / SKILL_NAME)
    backup_root = _create_staging_dir(
        logical.parent,
        prefix=f".{SKILL_NAME}.legacy-migration.",
    )
    backup_path = backup_root / SKILL_NAME
    snapshot = SkillSnapshot(logical, True, backup_root, backup_path)
    try:
        os.replace(logical, backup_path)
    except BaseException:
        discard_skill_snapshot(snapshot)
        raise
    return snapshot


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


def _skill_tree_files(path: Path) -> list[Path]:
    _assert_skill_directory_chain(path, allow_missing_tail=False)
    files: list[Path] = []

    def failed(exc: OSError) -> None:
        raise CoreError(
            "skill_target_unsafe",
            "Skill tree cannot be enumerated safely",
            path=str(path),
        ) from exc

    for current_raw, directory_names, file_names in os.walk(
        path,
        topdown=True,
        onerror=failed,
        followlinks=False,
    ):
        current = Path(current_raw)
        _assert_skill_directory_chain(current, allow_missing_tail=False)
        for name in sorted(directory_names):
            _assert_skill_directory_chain(
                current / name,
                allow_missing_tail=False,
            )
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


def _physical_skill_directory_exists(path: Path) -> bool:
    logical = logical_absolute(path)
    _assert_skill_directory_chain(logical.parent, allow_missing_tail=False)
    return _assert_skill_directory_chain(logical, allow_missing_tail=True) is not None


def build_skill_files() -> dict[str, str]:
    return {
        "SKILL.md": _skill_markdown().replace("agent-memory rule ", CLI_COMMAND + " rule "),
        "agents/openai.yaml": (
            "interface:\n"
            "  display_name: Agent Memory\n"
            "  short_description: Publish authorized collaboration rules.\n"
        ),
        CLI_ENTRY: (
            "import sys\n"
            "sys.dont_write_bytecode = True\n"
            "from agent_memory_sidecar.cli import main\n"
            "raise SystemExit(main(daily_only=True))\n"
        ),
        **{
            f"scripts/agent_memory_sidecar/{path.name}": path.read_text(encoding="utf-8")
            for path in sorted(Path(__file__).parent.glob("*.py"))
            if path.name not in DAILY_SKILL_EXCLUDED_MODULES
        },
    }


def skill_package_sha256(files: dict[str, str] | None = None) -> str:
    digest = hashlib.sha256()
    for relative, content in sorted((files or build_skill_files()).items()):
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        digest.update(content.encode("utf-8"))
        digest.update(b"\0")
    return digest.hexdigest()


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
    if set(
        item.relative_to(logical).as_posix()
        for item in _skill_tree_files(logical)
    ) != set(expected):
        return None
    return skill_package_sha256(values)


def plan_skill_install(*, root: Path | None = None) -> SkillPlan:
    skill_root = logical_absolute(root or default_user_skill_root())
    _assert_skill_directory_chain(skill_root, allow_missing_tail=True)
    target = skill_root / SKILL_NAME
    canonical = skill_package_sha256()
    installed = installed_skill_sha256(target)
    return SkillPlan(
        path=target,
        action="noop" if installed == canonical else "install",
        canonical_sha256=canonical,
        installed_sha256=installed,
    )


def snapshot_skill(*, root: Path | None = None) -> SkillSnapshot:
    path = plan_skill_install(root=root).path
    path.parent.mkdir(parents=True, exist_ok=True)
    _assert_skill_directory_chain(path.parent, allow_missing_tail=False)
    backup_root = _create_staging_dir(
        path.parent,
        prefix=f".{SKILL_NAME}.setup-snapshot.",
    )
    backup_path = backup_root / SKILL_NAME
    existed = _physical_skill_directory_exists(path)
    if existed:
        shutil.copytree(path, backup_path, symlinks=True)
    return SkillSnapshot(path, existed, backup_root, backup_path)


def restore_skill(snapshot: SkillSnapshot) -> None:
    if _physical_skill_directory_exists(snapshot.path):
        shutil.rmtree(snapshot.path)
    if snapshot.existed:
        _physical_skill_directory_exists(snapshot.backup_path)
        os.replace(snapshot.backup_path, snapshot.path)
    discard_skill_snapshot(snapshot)


def discard_skill_snapshot(snapshot: SkillSnapshot) -> None:
    if _physical_skill_directory_exists(snapshot.backup_root):
        shutil.rmtree(snapshot.backup_root, ignore_errors=True)


def install_skill(*, root: Path | None = None) -> SkillPlan:
    plan = plan_skill_install(root=root)
    if plan.action == "noop":
        return plan
    plan.path.parent.mkdir(parents=True, exist_ok=True)
    _assert_skill_directory_chain(plan.path.parent, allow_missing_tail=False)
    backup = plan.path.parent / f".{SKILL_NAME}.previous"
    if _physical_skill_directory_exists(backup):
        if _physical_skill_directory_exists(plan.path):
            shutil.rmtree(backup)
        else:
            os.replace(backup, plan.path)
    stage: Path | None = _create_staging_dir(
        plan.path.parent,
        prefix=f".{SKILL_NAME}.",
    )
    _physical_skill_directory_exists(stage)
    installed_new = False
    try:
        for relative, content in build_skill_files().items():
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
            raise RuntimeError("installed Agent Memory Skill checksum mismatch")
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


def _skill_markdown() -> str:
    return """---
name: agent-memory
description: Manage collaboration rules in Codex AGENTS.md only when the user explicitly asks to remember, list, edit, consolidate, or revoke a rule. Do not activate on ordinary tasks, one-off instructions, project-owned facts, or routine Git work.
---

# Agent Memory (Codex L3)

Only `AGENTS.md` is the must-apply behavior owner. Stay completely silent on ordinary tasks.

## Self-contained command entry

Resolve `<skill-dir>` from the actual loaded path of this `SKILL.md` and `<python>` from an observed Python 3.11+ binary on this host (PowerShell: prefix quoted path with `&`). Run from the active project directory preserving `CODEX_HOME`, keeping `-B -S` so no bytecode is written and no external `PYTHONPATH` or `site-packages` is needed. Only `{rule, doctor}` run here; four-host global sync uses `agent-memory sync`.

## Workflow

1. **Read current rules first**: run `agent-memory rule list` (pass `--target global_agents|project_agents` when known). If an existing rule or loaded project document already enforces the behavior, explain that clearly and do not write. Keep project facts and long workflows in project docs or skills, not in `AGENTS.md`.
2. **Plan before writing**: run read-only `agent-memory rule plan` (with `--from-json '<7-field-json>' [--supersedes <rule_id>]...` for add/edit/consolidate, or `--revoke <rule_id>` for revoke) against the effective host `AGENTS.md` target (never the canonical source checkout directly). Inspect the returned Unified Diff, `x / 8,192 B` budget bar (`1,024 B` per rule), and `replaced_rules`. When editing or consolidating, preserve every existing obligation and exception; if over budget or blocked, stop without writing.
3. **Apply once with explicit authorization**:
   - Seven JSON fields: `trigger`, `action`, `skip_boundary`, `scope` (`project` | `global`), `why`, `evidence`, `instruction_target` (`project_agents` | `global_agents`). Only `When / Do / Skip` and derived `rule_id` are written to `AGENTS.md`.
   - An unambiguous explicit remember, edit, or revoke request authorizes that exact change in one step using the current turn's `approval_ref` (`agent-memory rule apply --from-json '<json>' --approval-ref <ref> [--supersedes <id>]...` or `agent-memory rule revoke <rule_id> --approval-ref <ref>`). Never expose `approval_ref`, internal commands, or raw JSON to the user.
   - If scope, wording, or consolidation tradeoffs are ambiguous, show the Unified Diff and budget bar first and wait for one user confirmation before applying with the confirmation turn's `approval_ref`.
4. **Verify and report honestly**:
   - Read back the updated target with `agent-memory rule list`.
   - For global rules (`publication_required=true`), local `~/.codex/AGENTS.md` and the bound canonical source are updated together immediately; commit/push the private canonical Git repo separately and report local effect, Git publication, and later-task adoption as separate facts.
   - On failure (or `instruction_cleanup_required`), never retry a consumed approval; report the actual target state directly.
"""
