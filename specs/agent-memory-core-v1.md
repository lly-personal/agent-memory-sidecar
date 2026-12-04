# Agent Memory Core Contract (v3.0 Lock & Plan-Hash Runtime)

Status: Accepted
Owner: project_docs
Decision owner: user
Updated at: 2026-12-04
Implements: ADR 0059, ADR 0081, ADR 0085, ADR 0086

## Acceptance criteria

### AC-1 — Single behavior authority

Only a rule parsed from the actual project `AGENTS.md` or enrolled host global instruction file can be `生效中`. Git checkouts, JSON sync metadata, Skills, Memories, tests, and Agent prose cannot create behavior state.

### AC-2 — Zero-SQLite JSON sync & binding state

Core v3.0 retires the seven-table SQLite `memory.sqlite`, `.pyz` zipapp, and per-turn Codex hooks (ADR 0086). Workstation sync and host bindings live solely in `~/.agents/agent-memory/instruction-sync.json` (`global_instruction_sync_v2`), separating `editable_source_root` (local canonical Git checkout) from `source_root` (verified `origin/main` snapshot) and recording per-host `bindings` (`source_file_sha256`, `target_file_sha256`, `updated_at`). Existing `v0.5–v2.0` per-host `memory.sqlite` `global_instruction_binding` rows are migrated read-only without losing custom host paths or Antigravity two-file digests; pre-Core-v1 (`< v0.3.0`) stores fail closed with `migration_required` (`v0.8.0` bridge).

### AC-3 — Payload and locked `plan_hash` compare-and-swap

The canonical rule payload contains exactly `trigger`, `action`, `skip_boundary`, `scope`, `why`, `evidence`, and `instruction_target` (`project/project_agents` or `global/global_agents`).

`agent-memory rule plan` computes a deterministic `plan_hash` over `(instruction_target, target_path, target_before_sha256, target_after_sha256, operation, proposal_sha256 | rule_id, supersedes)`. `rule apply` and `rule revoke` acquire cross-process `lock_paths()` over all affected files, re-read targets under lock, and reject any changed preimage (`stale_plan` / `instruction_drift` / `global_instruction_drift`) before mutating a single byte. Two cooperating writers racing from the same baseline guarantee that at most one succeeds and zero approved edits are lost.

### AC-4 — Unified Diff planning, capacity backpressure, and multi-host atomic projection

`rule plan` (alias `rule preview`) returns standard Unified Diff (`diff`), per-rule (`1,024 B` UTF-8 LF) and managed-block (`8,192 B` physical newline) capacity measurements (`capacity`), `budget_bar`, `replaced_rules`, and `plan_hash` without mutating files.

Persistent rules contain only derived `rule_id` and `When / Do / Skip`; every byte outside the managed block stays byte-identical. Invalid encoding, duplicate blocks, `AGENTS.override.md` shadowing, drift, capacity failure, Antigravity `> 24,000 B` split overflow (`antigravity_rule_size_exceeded`), symlinks, Windows reparse points, non-regular files, and multi-hardlink targets fail closed.

Project mutations atomically update `<project>/AGENTS.md`. Global mutations lock and atomically update `editable_source_root/global/AGENTS.md` together with all enrolled local host targets (`codex`, `pi`, `claude`, `antigravity` `01/02`) and `instruction-sync.json` under crash-recovery journaling so local edits/revokes take effect immediately across all enrolled local hosts while setting `publication_required=true` for Git commit/push.

### AC-5 — Workspace-bounded session digest (`agent-memory digest`)

Read-only `agent-memory digest` scans local session logs strictly matching the target `--workspace` across Codex, Pi (active `parentId` leaf-to-root branch), Claude Code, and Antigravity transcripts without touching live T3 `statev2.sqlite`, redacting credential tokens before output.

### AC-6 — Shared four-host `lly-memory` Skill & safe legacy decommission

`setup --apply` installs `skills/lly-memory` into `~/.agents/skills/lly-memory` and `~/.claude/skills/lly-memory` using exclusive `os.mkdir()` staging (preserving Windows `CodexSandboxUsers` inherited ACLs), writes `source.json` receipts and self-contained `python -B -S` `scripts/agent-memory.py` (`{rule,digest,doctor}`), blocks on any `pending_transaction_present` or `unpublished_legacy_rule_detected`, and cleanly removes registered Sidecar `runtime-hook` entries from `~/.codex/hooks.json` (preserving unrelated hooks), legacy `agent-memory` skill copies, and migrated `memory.sqlite` files.

### AC-7 — Evidence boundary

Automated tests prove contracts, lock contention, physical containment, packaging, and isolated CLI/sandbox execution. Real new-task adoption and continuity remain separately observed (`COMPATIBILITY.md`).
