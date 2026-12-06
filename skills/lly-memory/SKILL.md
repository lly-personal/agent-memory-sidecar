---
name: lly-memory
description: "Four-host on-demand collaboration memory router and bounded AGENTS.md rule publisher across Codex, Antigravity/T3, Pi, and Claude Code. Activate ONLY when the user explicitly asks to: (1) retrospect recent sessions and distill reusable lessons/anti-patterns to their canonical owners, (2) audit AGENTS.md rules for bloat/overlap/headroom, (3) map an unfamiliar repository's core flow and boundaries, or (4) list, plan, apply, consolidate, revoke, or sync collaboration rules. Stay completely silent on ordinary coding or Git tasks."
metadata:
  version: 4.0.0
---

# Agent Memory (`lly-memory`)

`AGENTS.md` is the **only** must-apply behavior authority. Keep `0 ms` / `0 B` overhead on ordinary tasks; never run unsolicited background scans or mutate instructions without explicit foreground user confirmation.

## Entrypoint

Resolve `<skill-dir>` from the loaded path of this `SKILL.md` and `<python>` from an observed Python 3.11+ interpreter (PowerShell: `& "<python>"`). Run from the active project directory with `-B -S` (no bytecode, no external `PYTHONPATH`):

```text
"<python>" -B -S "<skill-dir>/scripts/agent-memory.py" <rule|audit|digest|doctor> ...
```

For cross-workstation four-host global synchronization or workstation setup, run installed `agent-memory sync` / `agent-memory setup`.

## Route by User Intent

| Intent | Action |
| :--- | :--- |
| **1. Retrospect Sessions (`Retro`)** | 1. In T3 Code, pair native `t3_thread_search` / `t3_thread_list` + `t3_thread_read` for current-project threads (never read `statev2.sqlite`).<br>2. Run `"<python>" -B -S "<skill-dir>/scripts/agent-memory.py" digest --workspace "<project-root>" --days 14 --limit 10` (automatically aggregates Git worktrees across Codex, Pi, Claude, and Antigravity and strips template boilerplate/secrets).<br>3. Inspect `rule list` and `audit`, then classify **both effective patterns and falsified anti-patterns** via the **Six-Outcome Owner Router** below before proposing any edit. |
| **2. Audit Rule Health (`Audit`)** | Run `audit --target all --format human` to inspect budget headroom (`x / 8,192 B` and Antigravity `<= 24 KB` shards), dangling charter references, oversized rules, and overlap candidates. |
| **3. Map Repository (`Inspect`)** | Read entrypoints (`README.md`, `AGENTS.md`, `docs/specs/` or public interfaces) read-only. Present a concise causal map: **real pain point -> core flow -> physical guardrails & failure boundaries**. |
| **4. Add / Update / Revoke Rules (`Rule`)** | Follow the **Low-Friction Diff & `8,192 B` Rule Workflow** below. |
| **5. Sync Global Rules (`Sync`)** | Run `agent-memory sync --dry-run --format human`, review host actions, confirm with the user, then run `agent-memory sync --apply`. |

## Six-Outcome Owner Router (Anti-Bloat Gate)

Route every candidate lesson to the **lowest-cost authoritative owner**:

1. **`already_covered`** — Existing charter, project `AGENTS.md`, or skill already covers it: cite file/line and **write nothing**.
2. **`no_persistent_owner`** — One-off task context or transient incident: solve in place and **write nothing**.
3. **`deterministic_script_or_test`** — Checkable invariant or regression trap: encode as a unit test or gate script (`0 B` prompt cost).
4. **`project_agents_or_adr`** — Repo-specific architecture, build, or release constraint: route to `<project>/AGENTS.md` or ADR.
5. **`on_demand_personal_skill`** — Domain/workflow procedure or domain anti-pattern: update that skill's `SKILL.md` / `references/` (`0 B` daily cost when uninvoked).
6. **`global_managed_rule_block`** — Cross-project, high-frequency boundary (`<= 1,024 B` per rule, `<= 8,192 B` total): prefer updating an existing semantic slug or consolidating over appending.

## Low-Friction Diff & `8,192 B` Rule Workflow

1. **Inspect**: Run `rule list --target <project_agents|global_agents> --format human`.
2. **Preview read-only (`rule plan`)**:
   - Use a stable lowercase **semantic slug** (`--id cleanup-refusal` etc.; existing `rule_<12hex>` IDs remain fully compatible for update/revoke).
   - Run `rule plan --id <slug> --when "<trigger>" --do "<action>" --skip "<boundary>" --scope <project|global> [--supersedes <old_id>...] --format human` (or `--from-json <file|json>`, or `--revoke <rule_id>`).
   - Verify `status == "ready"`, inspect the Unified Diff, `x / 8,192 B` budget bar, and `replaced_rules` (never drop an existing `Skip` boundary silently).
3. **Require one explicit foreground confirmation**:
   - Show the Unified Diff and `x / 8,192 B` budget bar to the user and wait for explicit confirmation (unless that exact diff was already confirmed in this turn).
4. **Apply under lock & verify readback**:
   - Run `rule apply ... --yes` (or `--plan-hash <hash>`) / `rule revoke <id> --yes`.
   - Read back `rule list`. For `global` rules (`publication_required=true`), local `global/AGENTS.md` and all enrolled local host projections update atomically together; push the private canonical Git repo separately when authorized, and report **local deployment**, **Git publication**, and **future-session adoption** separately.
