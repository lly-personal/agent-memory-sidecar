# Agent Memory Sidecar (v3.0)

Agent Memory Sidecar is an isomorphic four-host collaboration-rule publisher, workspace-bounded session retrospection router, and global instruction synchronizer across **Codex, Antigravity / T3, Pi, and Claude Code**:

```text
session retro & 6-outcome routing -> rule plan (Unified Diff + 8 KiB budget + plan_hash)
  -> explicit foreground confirmation -> locked atomic apply -> four-host sync -> revoke
```

`AGENTS.md` is the **only** must-apply behavior authority. `v3.0` ([ADR 0086](docs/decisions/0086-v3-four-host-isomorphic-convergence.zh.md)) retires the local SQLite database, `.pyz` zipapp, and per-turn shell hooks—eliminating per-turn overhead while preserving cross-process `lock_paths()` exclusive locks, under-lock `plan_hash` compare-and-swap, `8,192 B` capacity backpressure, Antigravity `<= 24,000 B` rule splitting, and Windows/POSIX physical target containment.

Read the active design in [L1 axioms](docs/specs/axioms.md), [L2 topology](docs/specs/topology.md), [L3 interface](docs/specs/interface.md), [COMPATIBILITY.md](COMPATIBILITY.md), and [ADR 0086](docs/decisions/0086-v3-four-host-isomorphic-convergence.zh.md).

## Four-Host Isomorphic Capability Matrix

| Host | Shared Skill (`$lly-memory`) | Global Sync (`agent-memory sync`) | Session Digest & Rule Governance |
|---|---|---|---|
| **Codex** | `~/.agents/skills/lly-memory` | Active (`~/.codex/AGENTS.md`) | Active (`digest` + `rule list/plan/apply/revoke --plan-hash`) |
| **Antigravity · T3** | `~/.agents/skills/lly-memory` | Active (explicit opt-in `config/rules/01-global-charter.md` + `02-confirmed-rules.md`, `<= 24,000 B` each) | Active (native T3 MCP threads + `digest` + `rule` with `<= 24 KB` guard) |
| **Pi** | `~/.agents/skills/lly-memory` | Active (`~/.pi/agent/AGENTS.md`) | Active (`digest` with `/tree` branch walk + `rule`) |
| **Claude Code** | `~/.claude/skills/lly-memory` | Active (explicit opt-in `~/.claude/CLAUDE.md`) | Active (`digest` + `rule`) |

> Historical anchors: `v2.0.0` ([ADR 0085](docs/decisions/0085-v2-ablation-and-core-convergence.zh.md)) is the final SQLite/Hook release; `v0.8.0` remains the immutable historical anchor for retired Scout/Bootstrap and pre-Core-v1 two-hop Store migration.

## CLI

```powershell
# Four-host global instruction sync (default --dry-run; alias: instructions sync)
agent-memory sync --dry-run
agent-memory sync --apply --plan-hash <hash>
agent-memory sync --unenroll-claude [--apply --plan-hash <hash>]
agent-memory sync --unenroll-antigravity [--apply --plan-hash <hash>]

# Workspace-bounded session retrospection (secret-redacted, read-only)
agent-memory digest [--workspace <dir>] [--days 14] [--limit 10] [--format human]

# Four-host rule planning, locked apply, list, and revoke
agent-memory rule list [--target global_agents|project_agents] [--format human]
agent-memory rule plan --from-json .\rule.json [--supersedes <rule_id>...] [--format human]
agent-memory rule plan --revoke <rule_id> [--format human]
agent-memory rule apply --from-json .\rule.json --plan-hash <hash> [--supersedes <rule_id>...]
agent-memory rule revoke <rule_id> --plan-hash <hash>

# Shared lly-memory skill installation, legacy SQLite/Hook migration & health check
agent-memory setup [--apply] [--global-rules-source <dir>]
agent-memory doctor [--format human]
```

JSON responses use `agent_memory_result_v1` (`0` = success/noop, `1` = error); pass `--format human` for concise terminal output with Unified Diff and `x / 8,192 B` budget bar. Compatibility aliases `instructions sync`, `rule preview`, and `rule deploy` remain supported.

## Install & Upgrade

### 1. From verified immutable GitHub Release (recommended)

Install the Core wheel directly from the immutable `v3.0.0` GitHub Release (verify `SHA256SUMS` first):

```powershell
python -m pip install .\agent_memory_sidecar-3.0.0-py3-none-any.whl
agent-memory setup --apply --global-rules-source <canonical-repo>
agent-memory doctor
```

Or use the single-source thin cold-start installer:

```powershell
python -B plugins/agent-memory-sidecar/skills/agent-memory-bootstrap-anchor/scripts/install.py bootstrap --version v3.0.0 --apply
```

### 2. Optional cold-start thin anchor manifests (fresh machines without Python CLI yet)

```powershell
# Codex
codex plugin marketplace add lly-personal/agent-memory-sidecar --ref v3.0.0
codex plugin add agent-memory-sidecar@agent-memory

# Pi
pi install git:github.com/lly-personal/agent-memory-sidecar@v3.0.0

# Claude Code
claude plugin marketplace add https://github.com/lly-personal/agent-memory-sidecar.git#v3.0.0
claude plugin install agent-memory-sidecar@agent-memory --scope user
```

Upgrading from `v0.5–v2.0` via `agent-memory setup --apply` verifies zero interrupted journals and zero unpublished rules, migrates per-host SQLite `global_instruction_binding` rows into `~/.agents/agent-memory/instruction-sync.json`, installs `lly-memory` into `~/.agents/skills/lly-memory` and `~/.claude/skills/lly-memory`, and removes Sidecar's legacy Codex hooks while preserving unrelated hooks.

## Verification & Release

```powershell
$env:PYTHONPATH='src'
$env:PYTHONDONTWRITEBYTECODE='1'
python -B -m unittest discover -v
python -B scripts/check_doc_links.py
python -B scripts/sync_release_versions.py --check
git diff --check

# Installed self-contained skill entry check (no PYTHONPATH)
Remove-Item Env:PYTHONPATH -ErrorAction SilentlyContinue
python -B -S "$env:USERPROFILE\.agents\skills\lly-memory\scripts\agent-memory.py" doctor
```

See [docs/user-guide.zh.md](docs/user-guide.zh.md), [SECURITY.md](SECURITY.md), [PRIVACY.md](PRIVACY.md), [THREAT_MODEL.md](THREAT_MODEL.md), and [CONTRIBUTING.md](CONTRIBUTING.md).
