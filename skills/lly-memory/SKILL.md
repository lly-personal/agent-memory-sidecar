---
name: lly-memory
description: "Four-host on-demand collaboration memory router and bounded AGENTS.md rule publisher across Codex, Antigravity/T3, Pi, and Claude Code. Activate ONLY when the user explicitly asks to: (1) retrospect recent sessions and distill reusable lessons/anti-patterns to their canonical owners, (2) map an unfamiliar repository's core flow and boundaries, or (3) list, plan, consolidate, apply, revoke, or sync collaboration rules. Stay completely silent on ordinary coding or Git tasks."
metadata:
  version: 3.0.0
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
