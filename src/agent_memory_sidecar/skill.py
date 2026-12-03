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
CLI_COMMAND = '"<python>" -B "<skill-dir>/scripts/agent-memory.py"'
DAILY_SKILL_EXCLUDED_MODULES = frozenset({"core_cutover.py", "instruction_sync.py"})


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
        "SKILL.md": _skill_markdown().replace("agent-memory ", CLI_COMMAND + " "),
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
description: Manage collaboration rules when the user asks to remember, view, audit, edit or revoke one, or replies to a pending memory proposal. Also use after a concrete correction or stated preference applies to future tasks, even without a remember command. Do not use for one-off instructions, project-owned facts, transient failures, guesses, secrets, ordinary continuation, status, or routine Git work.
---

# Agent Memory

North star: `discover -> authorize -> deploy -> later-task behavior -> revoke`.

## Installed command entry

Resolve `<skill-dir>` from the actual loaded path of this SKILL.md and `<python>` from an observed Python 3.11+ interpreter on this host (check version first; do not guess paths). Execute from the current primary project directory preserving `CODEX_HOME` (PowerShell: prefix quoted path with `&`). Always keep `-B` so running the Skill does not mutate its installed tree. Do not depend on global console commands, pip, source checkouts, or `PYTHONPATH`. Only rule, proposal, and doctor operations run here; installation and multi-host instruction sync belong to the verified Bootstrap.

## Task boundary and visibility

Finish the current task before any Agent Memory process commentary. The description above is the single admission rule; if it does not apply, stay completely silent.

Once this Skill is invoked, or the Agent tells the user that Agent Memory will be, is being, or was used, the final reply must end with exactly one real terminal artifact from **Terminal outcomes**. Commentary, capability delivery, a command starting, or a future-tense promise is never a result. Never expose event refs, tokens, internal commands, raw JSON, or diagnostic labels to the user.

## Admission

Mechanism development, engineering validation, or agreement on candidate value does not authorize formal Owner mutation; validate writes/revocation against isolated fixtures only.

Distinguish a future collaboration preference from a one-off instruction. A concrete future preference can qualify for at most one proposal after the ordinary task completes, without asking the user to repeat it as a remember command. Requests to view, edit, or revoke existing rules and replies to a pending proposal are operations, not new candidates: resolve natural-language revocation against actual rules (unambiguous request authorizes that scoped removal once; ambiguous targets stay unresolved). Confirm a pending proposal with the same rule content and current reply event; never replace confirmation with direct deployment. Read back the actual target after mutation.

Before classifying any candidate (including `already_covered`), run `agent-memory rule list` (pass `--target global_agents|project_agents` when target is known) and reread any project authority already required for the task (do not scan the whole project). Classify once:

- `no_candidate`: no evidenced reusable behavior. No token, no write.
- `already_covered`: enforced by an actual rule or loaded project authority. No token, no write.
- `add`: genuinely independent collaboration behavior.
- `replace`: corrects one existing rule (`--supersedes <rule-id>`).
- `consolidate`: replaces multiple overlapping rules (repeated `--supersedes <rule-id>` + exact before/after).
- `route_to_owner`: project facts, design, status, or procedures belong to their formal project Owner or Skill, not the managed block.

Uncertain relations produce a clarification draft only (never `待确认`, no token); once invoked, do not silently exit after `rule list`.

## Capacity preflight and formal Owner delivery

Owner placement follows content authority, not spare bytes. Mandatory independent behavior belongs in `AGENTS.md`; project facts and procedures belong in their formal Owner or Skill.

1. Resolve target from `rule list` and current binding. For global changes, check canonical/local parity and preview the effective host `AGENTS.md` target (not the canonical checkout or an arbitrary `--target-file`).
2. Before creating/confirming a proposal or explicit deploy, run read-only `agent-memory rule preview --target-file <observed-owner> --from-json '<same-json>' [--supersedes <rule-id>]...` (or `agent-memory rule preview-bundle --target-file <observed-owner> --from-json '<same-bundle-json>'` for Scout bundles).
3. Inspect both `capacity.rules` (1 KiB) and `capacity.managed_block` (8 KiB); a blocked result is not deployable.
4. For consolidation or routing, map every old obligation, trigger and exception to its retained rule or Owner section; never drop boundaries just to fit. If the necessary set still exceeds budget, report it undeployed and propose a budget/design review.
5. For `route_to_owner`, land authorized project edits in the formal Owner and read it back; if mandatory behavior requires reading that Owner, also deploy/verify an unshadowed `AGENTS.md` trigger. A link without a mandatory trigger is insufficient.
6. After authorized deployment, read back the actual target (and routed Owner if any), reporting routing proposed, Owner content landed, mandatory entry deployed, and later adoption separately.

Never substitute optional Memories, local notes, summaries, drafts, or direct `AGENTS.md` edits for formal rule deployment. If the host event is unavailable, leave storage unchanged and report it unverified.

## Proposal

Seven exact fields: `trigger`, `action`, `skip_boundary`, `scope`, `why`, `evidence`, `instruction_target` (default `scope=project`, `instruction_target=project_agents`; `global/global_agents` requires explicit cross-project authorization; never persist prompt/response text, `why`, or `evidence`). Run in the current primary project directory:

- Create: `agent-memory proposal create --source-event user_prompt:<event-id> --from-json '<json>' [--supersedes <rule-id>]...`
- Replace: `agent-memory proposal replace --source-event user_prompt:<event-id> --from-json '<json>' [--supersedes <rule-id>]...`
- Confirm: `agent-memory proposal confirm --approval-ref user_prompt:<event-id> --from-json '<same-json>' [--supersedes <same-rule-id>]...`
- Discard: `agent-memory proposal discard --approval-ref user_prompt:<event-id>`

Show at most one card, after create succeeds:

> **记忆建议**（本项目 / 跨项目）
> {action}（适用：{trigger}；不适用：{skip_boundary}）
> 回复 **记住** / **修改：…** / **忽略**。当前尚未写入，现有规则未变更。

## Scout bundle handoff

Treat one or more confirmed cards from a Global Owner Scout Review Pack as one atomic bundle (single card = bundle of size one).

Use the installed Scout's `recover-delivery --artifact-root <original-host-output-root>` with the original native `prepare-delivery` manifest (or legacy `verify-final` for old artifact links), binding `--report-hash` to the selected Review Pack hash. Read selected cards from that immutable artifact without regenerating discovery or trusting copied summaries. Missing, changed, or ambiguous artifacts block confirmation; refresh only affected previews if original bindings are unavailable.

1. Accept only exact `card_id@selection_token` pairs from the same Review Pack, scope, and target via canonical `确认 <card_id>@<token>[、...]` (or with every `@` escaped once as Markdown `\\@`). Preserve the original user event; do not mix confirm with edit/route/ignore.
2. Reread target with `agent-memory rule list --target <instruction-target>`, verify global parity when applicable, and jointly recompute all selected cards on that fresh snapshot.
3. Run `rule preview-bundle`. If blocked, execute no write. If relations, text, supersedes, or target changed materially, show one refreshed aggregate before/after and ask once.
4. Otherwise execute one command: `agent-memory rule deploy-bundle --approval-ref user_prompt:<event-id> --from-json '<rule_revision_bundle_v2-json>'`. The bundle succeeds completely or changes no Owner bytes; never loop `rule deploy`.
5. Unselected Project Cards keep immutable project evidence and only rebase integration previews if later selected.

## Explicit operations

- Deploy: `agent-memory rule deploy --approval-ref user_prompt:<event-id> --from-json '<json>'` (add `--supersedes <rule-id>` for edit; repeat for consolidate)
- Deploy Scout bundle: `agent-memory rule deploy-bundle --approval-ref user_prompt:<event-id> --from-json '<rule_revision_bundle_v2-json>'`
- View: `agent-memory rule list`
- Revoke: `agent-memory rule revoke <rule-id> --approval-ref user_prompt:<event-id>`

An unambiguous explicit remember utterance is the one authorization; do not ask twice. Echo final `When / Do / Skip / scope` on explicit deploy (for an unchanged pending proposal confirmation, the card already displayed those fields), preflight, deploy, and read back. For global writes with `publication_required=true`, complete private-Git commit/push and report local effect vs. cross-device publication separately.

On failure, preserve the task result and state only supported `未保存` / `未部署` / `未证明`. Exception: `instruction_cleanup_required` with `operation_committed=true` means the write committed; read actual targets via `rule list`, report real state plus pending cleanup, and never retry the consumed approval.

## Terminal outcomes

Place one concise plain-Chinese outcome as the last Agent Memory block (never leak tokens, hashes, or raw JSON):

- Explicit audit with no candidate: `本次核查未发现需要沉淀的新规则，未创建建议，现有规则未变更。`
- Covered by actual authority: `该要求已被当前规则覆盖，未创建建议，现有规则未变更。`
- Routing proposed only: `该内容更适合留在{正式 owner}，未新增长期行为规则，现有规则未变更。`
- Owner landed, mandatory entry missing/failed: `交付未完成：已写入{正式 owner}，但必需的行为入口尚未部署。`
- Owner landed, no mandatory rule needed: `已写入{正式 owner}，无需新增行为规则。`
- Proposal created: show the confirmation card above (`当前尚未写入，现有规则未变更。`).
- Explicit deploy or proposal confirmation succeeded: `已写入{范围}规则，当前生效中（后续新任务采用待观察；随时可说“查看/撤销规则”）。`
- Atomic Scout bundle succeeded: after summarizing selected scopes, `已整包写入 {数量} 条{范围}规则，当前生效中（后续新任务采用待观察）。`
- Revoke succeeded: `已从{范围}规则撤销（当前会话可能仍保留先前已加载的指令，新任务起生效）。`
- Clarification required: after the draft, `需要确认：{待澄清内容}。当前未创建建议，现有规则未变更。`
- Proposal/classification failed: `未保存：{已证明事实}，现有规则未变更。`
- Deploy/edit/consolidate/revoke failed: `未部署：{已证明事实}，现有规则未变更。`
- Committed with incomplete cleanup: `规则操作已提交，但事务清理待完成；当前目标状态：{实际 target 读回状态，无法读回则未证明}。`
"""
