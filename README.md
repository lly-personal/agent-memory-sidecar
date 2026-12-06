# Agent Memory Sidecar (v4.0)

Agent Memory Sidecar is an isomorphic four-host collaboration-rule publisher, cross-worktree session retrospection router, anti-bloat rule auditor, and global instruction synchronizer across **Codex, Antigravity / T3, Pi, and Claude Code**:

```text
cross-worktree session digest + audit -> 6-outcome owner routing
  -> rule plan (semantic slug + Unified Diff + 8 KiB budget)
  -> explicit confirmation -> single-lock atomic apply -> 4-host sync -> revoke
```

`AGENTS.md` is the **only** must-apply behavior authority. `v4.0` ([ADR 0087](docs/decisions/0087-v4-same-uid-ablation-and-low-friction-convergence.zh.md)) completes the single-user same-UID ablation (~75% code reduction): replacing Win32 `ctypes` ACLs, dual directory WALs, full-repo sync clones, fragile hash-only IDs, and 64-hex CLI ceremonies with a minimal stdlib core (`fs_safe`, `rules`, `sync`, `digest`, `setup`, `cli`), stable semantic rule slugs (100% compatible with legacy `rule_<12hex>`), Git common-dir worktree recall, and read-only `audit`.

Read the active design in [L1 axioms](docs/specs/axioms.md), [L2 topology](docs/specs/topology.md), [L3 interface](docs/specs/interface.md), [COMPATIBILITY.md](COMPATIBILITY.md), and [ADR 0087](docs/decisions/0087-v4-same-uid-ablation-and-low-friction-convergence.zh.md).

## Four-Host Isomorphic Capability Matrix

| Host | Shared Skill (`$lly-memory`) | Global Sync (`agent-memory sync`) | Digest, Audit & Rule Governance |
|---|---|---|---|
| **Codex** | `~/.agents/skills/lly-memory` | Active (`~/.codex/AGENTS.md`) | Active (`digest` incl. worktrees + `audit` + `rule`) |
| **Antigravity · T3** | `~/.agents/skills/lly-memory` | Active (explicit opt-in `config/rules/01-global-charter.md` + `02-confirmed-rules.md`, `<= 24,000 B` each) | Active (native T3 MCP + T3/CLI `digest` + `audit` + `rule`) |
| **Pi** | `~/.agents/skills/lly-memory` | Active (`~/.pi/agent/AGENTS.md`) | Active (workspace-first `digest` + `/tree` walk + `audit` + `rule`) |
| **Claude Code** | `~/.claude/skills/lly-memory` | Active (explicit opt-in `~/.claude/CLAUDE.md`) | Active (workspace-first `digest` + `audit` + `rule`) |

> Historical anchors: `v3.0.0` ([ADR 0086](docs/decisions/0086-v3-four-host-isomorphic-convergence.zh.md)) is the bridge release for pre-v3 SQLite/Hook upgrades; `v2.0.0` ([ADR 0085](docs/decisions/0085-v2-ablation-and-core-convergence.zh.md)) is the final SQLite/Hook release; `v0.8.0` remains the immutable historical anchor for retired Scout/Bootstrap.

## CLI

```powershell
# Four-host global instruction sync (zero-clone git fetch/show; alias: instructions sync)
agent-memory sync --dry-run --format human
agent-memory sync --apply
agent-memory sync --unenroll-claude --apply
agent-memory sync --unenroll-antigravity --apply

# Cross-worktree four-host session retrospection (secret-redacted, boilerplate-stripped)
agent-memory digest --workspace . --days 14 --limit 10 --format human

# Read-only anti-bloat, headroom, cross-reference & overlap audit
agent-memory audit --target all --format human

# Four-host rule planning, low-friction apply, list & revoke (semantic slugs + legacy rule_<12hex> compat)
agent-memory rule list --target global_agents --format human
agent-memory rule plan --id cleanup-refusal --when "..." --do "..." --skip "..." --scope global --format human
agent-memory rule apply --id cleanup-refusal --when "..." --do "..." --skip "..." --scope global --yes
agent-memory rule revoke cleanup-refusal --scope global --yes

# Shared single-source lly-memory skill setup & zero-subprocess health check
agent-memory setup --apply --global-rules-source <canonical-repo> [--prune-legacy-cache]
agent-memory doctor --format human
```

JSON responses use `agent_memory_result_v1` (`0` = success/noop, `1` = error). Optional `--plan-hash <sha256>` and legacy 7-field `--from-json` inputs remain supported alongside `instructions sync`, `rule preview`, and `rule deploy`.

## Install & Upgrade

### 1. From verified immutable GitHub Release (recommended)

Install the Core wheel directly from the immutable `v4.0.0` GitHub Release (verify `SHA256SUMS` first):

```powershell
python -m pip install .\agent_memory_sidecar-4.0.0-py3-none-any.whl
agent-memory setup --apply --global-rules-source <canonical-repo>
agent-memory doctor --format human
```

Or use the single-source thin cold-start installer:

```powershell
python -B plugins/agent-memory-sidecar/skills/agent-memory-bootstrap-anchor/scripts/install.py bootstrap --version v4.0.0 --apply
```

### 2. Optional cold-start thin anchor manifests

```powershell
# Codex
codex plugin marketplace add lly-personal/agent-memory-sidecar --ref v4.0.0
codex plugin add agent-memory-sidecar@agent-memory

# Pi
pi install git:github.com/lly-personal/agent-memory-sidecar@v4.0.0

# Claude Code
claude plugin marketplace add https://github.com/lly-personal/agent-memory-sidecar.git#v4.0.0
claude plugin install agent-memory-sidecar@agent-memory --scope user
```

Upgrading from `v3.0.0` seamlessly reuses `~/.agents/agent-memory/instruction-sync.json` (`global_instruction_sync_v2`) and existing `rule_<12hex>` entries; pass `--prune-legacy-cache` to `setup --apply` to clean retired v3 `locks/` and `sources/` directories. Users upgrading from `< v3.0.0` (SQLite/Hook era) upgrade through immutable `v3.0.0` first.

## Verification & Release

```powershell
$env:PYTHONPATH='src'
$env:PYTHONDONTWRITEBYTECODE='1'
python -B -m unittest discover -v
python -B scripts/check_doc_links.py
python -B scripts/sync_release_versions.py --check
git diff --check
```

See [docs/user-guide.zh.md](docs/user-guide.zh.md), [SECURITY.md](SECURITY.md), [PRIVACY.md](PRIVACY.md), [THREAT_MODEL.md](THREAT_MODEL.md), and [CONTRIBUTING.md](CONTRIBUTING.md).
