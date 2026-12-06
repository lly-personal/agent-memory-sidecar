# Agent Memory Core Contract (v4.0 Same-UID Convergence)

Status: Accepted
Owner: project_docs
Decision owner: user
Updated at: 2026-12-07
Implements: ADR 0059, ADR 0081, ADR 0085, ADR 0086, ADR 0087

## Acceptance criteria

### AC-1 — Single behavior authority

Only a rule parsed from the actual project `AGENTS.md` or enrolled host global instruction file can be `生效中`. Git checkouts, JSON sync metadata, Skills, Memories, tests, and Agent prose cannot create behavior state.

### AC-2 — Minimal same-UID filesystem safety & JSON sync state

Core v4.0 uses a minimal same-UID safety kernel (`fs_safe.py`): same-directory atomic temp write (`fsync` + `os.replace`), `lstat` rejection of symlinks/reparse points and non-regular files, `os.mkdir()` directory creation preserving inherited Windows ACLs, one cross-platform exclusive lock file (`~/.agents/agent-memory/agent-memory.lock`), and credential pattern rejection/redaction. Workstation sync state lives solely in `~/.agents/agent-memory/instruction-sync.json` (`global_instruction_sync_v2`). Pre-v3 SQLite/Hook upgrades route through immutable `v3.0.0`.

### AC-3 — Stable semantic slugs, section-scoped planning & low-friction confirmation

Rules use stable lowercase semantic slugs (`^[a-z0-9][a-z0-9_-]{1,63}$`) so editing rule text never breaks external references (existing `rule_<12hex>` IDs remain 100% readable, updatable, and revocable). `rule plan` accepts lean CLI flags (`--id`, `--when`, `--do`, `--skip`, `--scope`) or JSON (including legacy 7-field JSON), preserves bytes outside the managed block verbatim, enforces `1,024 B` per-rule / `8,192 B` block / `24,000 B` Antigravity shard limits and `AGENTS.override.md` shadowing checks, and computes section-scoped `plan_hash` over the managed block so Charter edits never falsely lock out rule updates. `rule apply` and `rule revoke` run under the exclusive lock and require explicit confirmation (`--yes` or verified `--plan-hash`).

### AC-4 — Four-host zero-clone sync & atomic global rule projection

`agent-memory sync` reads `global/AGENTS.md` via local checkout or zero-clone `git fetch` + `git show` (blocking remote overwrites when local source is dirty or unpushed unless `--from-local`), applies `source / last_applied / target` 3-state hash drift protection across Codex, Pi, Claude Code, and Antigravity (`01-global-charter.md` + `02-confirmed-rules.md` with `trigger: always_on` frontmatter), and supports clean `--unenroll-claude` / `--unenroll-antigravity`. Global `rule apply`/`revoke` atomically updates `editable_source_root/global/AGENTS.md` and all enrolled local hosts together while refusing if any enrolled host drifted.

### AC-5 — Cross-worktree session digest & read-only anti-bloat audit

`agent-memory digest` aggregates the target workspace and all sibling Git worktrees via `git rev-parse --git-common-dir`, discovers Antigravity T3/CLI real brain paths and `transcript_full.jsonl` `<user_request>` / `PLANNER_RESPONSE.response`, applies workspace-first directory filtering for Pi (keeping active `/tree` walk) and Claude Code, strips `<t3_code_instructions>` and skill-dump boilerplate, and redacts credentials without touching T3 `statev2.sqlite`. `agent-memory audit` inspects capacity headroom, Antigravity shard sizes, dangling charter references, legacy hash IDs, oversized rules, and overlap candidates.

### AC-6 — Single-source `lly-memory` skill & fast zero-subprocess doctor

`pyproject.toml` maps `skills/lly-memory/` directly as package data (single source of truth). `setup --apply` installs `lly-memory` into `~/.agents/skills/lly-memory` and `~/.claude/skills/lly-memory` via `os.mkdir()` with `source.json` receipts and self-contained `python -B -S` `scripts/agent-memory.py`, and optionally prunes retired v3 `locks/`/`sources/` cache via `--prune-legacy-cache`. `doctor` performs fast read-only integrity and four-host parity checks.

### AC-7 — Evidence boundary

Automated tests prove invariants, concurrency locking, symlink containment, packaging, and isolated CLI execution. Cold-start usability and natural daily adoption remain separately observed (`COMPATIBILITY.md`).
