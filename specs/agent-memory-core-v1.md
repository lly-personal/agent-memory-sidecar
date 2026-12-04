# Agent Memory Core Contract (v1 Schema / v2.0 Runtime)

Status: Accepted
Owner: project_docs
Decision owner: user
Updated at: 2026-12-04
Implements: ADR 0057, ADR 0058, ADR 0059, ADR 0081, ADR 0083, ADR 0085

## Acceptance criteria

### AC-1 — Single behavior authority

Only a rule parsed from the actual project or global `AGENTS.md` can be `生效中`. SQLite, Git, Hook, Skill, Memories, tests, and Agent statements cannot create behavior state.

### AC-2 — Exact Core v1 Store schema (zero-migration preserved in v2.0)

The Store keeps the exact seven Core v1 tables (`CORE_SCHEMA_SHA256` unchanged so existing v0.5–v0.8 workstations upgrade with zero DB migration):

```text
core_schema
prompt_events
runtime_sessions
proposal_tokens
approval_consumptions
runtime_installation
global_instruction_binding
```

Legacy tables and generic `state` are forbidden. Prompt and proposal bodies are never persisted. In v2.0, `proposal_tokens` stays empty (passive proposal token commands are retired under ADR 0085).

### AC-3 — Payload and single-use authorization

The canonical payload contains exactly `trigger`, `action`, `skip_boundary`, `scope`, `why`, `evidence`, and `instruction_target`. Scope/target pairs are `project/project_agents` or `global/global_agents`.

Every approval consumption binds `rule_revision_v1` (proposal SHA-256, target, complete pre-mutation document SHA-256, and sorted unique superseded rule IDs) or the revoked rule's content SHA-256. Consumption is keyed by the resolved `source_event_id` and atomically rechecks current session/event, scope, and 7-day retention window inside the write transaction. Expired events, consumed refs, mismatched scopes, stale targets, and invalid superseded sets fail before any file mutation.

### AC-4 — Instruction repository, Unified Diff planning, and capacity backpressure

Read-only `agent-memory rule plan` (and compatibility alias `rule preview`) plans single additions, replacements, multi-rule consolidations (`--supersedes <id>`), or revocations (`--revoke <id>`) using the exact deployment planner without opening the Store or mutating files. It returns:

- standard Unified Diff (`diff`),
- per-rule (`1,024 B` UTF-8 LF) and managed-block (`8,192 B` physical newline) capacity measurements (`capacity`),
- a human-readable budget bar (`budget_bar`), and
- exact `replaced_rules` (`id / trigger / action / skip_boundary`) so consolidation and edits never silently drop boundaries.

Persistent rules contain only derived `rule_id` and `When / Do / Skip`. Every byte outside the managed block stays byte-identical. Invalid encoding, duplicate blocks, override shadowing (`AGENTS.override.md`), drift, capacity failure, symlinks, Windows reparse points, non-regular files, and multi-hardlink targets fail closed. There is no TTL, LRU, automatic deletion, or background compaction.

Project mutations atomically update the primary folder's `AGENTS.md`. Global mutations lock and atomically update both the bound canonical Git source (`global/AGENTS.md`) and local `~/.codex/AGENTS.md` under `transactions/` crash-recovery journaling so local revokes/writes take effect immediately offline; failure before DB commit restores both files. After DB commit, cleanup failure returns `instruction_cleanup_required` with `operation_committed=true` and `approval_consumed=true`.

### AC-5 — CLI and self-contained daily Skill

Public CLI surface:

```text
sync [--dry-run | --apply] ...        (alias: instructions sync)
rule list [--target ...]
rule plan (--from-json ... [--supersedes ...] | --revoke <rule_id>)
rule apply --from-json ... --approval-ref <ref> [--supersedes ...]
rule revoke <rule_id> --approval-ref <ref>
setup [--apply] [--global-rules-source <dir>] [--rebind-global-rules-source]
doctor
```

JSON output uses `agent_memory_result_v1` (`0` on success/noop, `1` on error); `--format human` renders concise terminal text. The Codex-only Skill installs under `$CODEX_HOME/skills/agent-memory` using exclusive `os.mkdir()` staging (preserving Windows `CodexSandboxUsers` inherited ACLs) and exposes `{rule,doctor}` via self-contained `python -B -S` execution without `PYTHONPATH` or `site-packages`.

### AC-6 — Slimmed Codex Runtime Hook

`setup --apply` builds an LF-canonicalized content-addressed zipapp, self-tests it, and registers `UserPromptSubmit` and `SessionStart(source=compact)` in `~/.codex/hooks.json`.

- `UserPromptSubmit` records a bounded prompt hash/envelope and emits only the pure `<=48 B` anchor `approval_ref=user_prompt:<event_id>` (zero ambient discovery prose).
- `SessionStart(source=compact)` read-only retransmits the same anchor for the active scope-matching prompt.
- `CoreDatabase(runtime=True)` enforces `journal_mode=PERSIST` and `synchronous=NORMAL`.
- Store directory and DB file enforce private permissions (`0700`/`0600` on POSIX; current user + SYSTEM DACL on Windows).
- `setup` and `doctor` run read-only preflight checks on `transactions/` and `instruction-sync-recovery.json`, failing closed with `pending_transaction_present` whenever an interrupted transaction exists.

### AC-7 — Legacy Store two-hop upgrade boundary

`core-cutover` is retired in v2.0 (ADR 0085). Encountering a pre-Core-v1 Store fails closed with `migration_required` and directs the user to upgrade through immutable release `v0.8.0` first before upgrading to `v2.x`.

### AC-8 — Evidence boundary

Automated tests prove contracts, deterministic storage, security containment, packaging, and configured runtime on isolated fixtures. Real new-task adoption and continuity remain separately observed (`COMPATIBILITY.md`).
