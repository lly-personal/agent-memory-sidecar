# Agent Memory Sidecar (v2.0)

Agent Memory Sidecar is a lean, user-authorized collaboration-rule publisher for Codex (**L3**) and an on-demand four-host global instruction synchronizer (**L1**):

```text
rule plan (Unified Diff + 8 KiB budget) -> explicit approval -> atomic AGENTS.md apply -> sync across hosts -> revoke
```

`AGENTS.md` is the **only** must-apply behavior authority. SQLite never becomes a second rule store—it only binds short-lived prompt event hashes for single-use authorization, crash-recovery checks, and local host bindings.

Read the active design in [L1 axioms](docs/specs/axioms.md), [L2 topology](docs/specs/topology.md), [L3 interface](docs/specs/interface.md), [COMPATIBILITY.md](COMPATIBILITY.md), and [ADR 0085](docs/decisions/0085-v2-ablation-and-core-convergence.zh.md).

## Four-Host Capability Boundary

| Host | L1 Global Sync (`agent-memory sync`) | L3 Rule Mutation (`agent-memory rule`) |
|---|---|---|
| **Codex** | Active (`~/.codex/AGENTS.md`) | **Active** (`$CODEX_HOME/skills/agent-memory` + slim `<=48 B` Hook) |
| **Pi** | Active (`~/.pi/agent/AGENTS.md`) | Blocked pending host-native confirmation ADR ([ADR 0083](docs/decisions/0083-multihost-capability-ladder.zh.md)) |
| **Claude Code** | Active (explicit opt-in `~/.claude/CLAUDE.md`) | Blocked pending ADR |
| **Antigravity** | Active (explicit opt-in two-file `config/rules/01-global-charter.md` + `02-confirmed-rules.md`, hard `<= 24,000 B` each) | Blocked pending ADR |

> Retired in `v2.0.0` ([ADR 0085](docs/decisions/0085-v2-ablation-and-core-convergence.zh.md)): `global-owner-scout`, `agent-memory-workstation-bootstrap`, `engineering-contract-review`, passive `AMBIENT_V4` per-turn prompt injection, `proposal` CLI ceremonies, and `core-cutover`. Immutable release `v0.8.0` remains the historical rollback and pre-Core-v1 two-hop upgrade anchor.

## CLI

```powershell
# L1: Four-host global instruction sync (default --dry-run; alias: instructions sync)
agent-memory sync --dry-run
agent-memory sync --apply --plan-hash <hash>
agent-memory sync --unenroll-claude [--apply --plan-hash <hash>]
agent-memory sync --unenroll-antigravity [--apply --plan-hash <hash>]

# L3 (Codex): Read-only Unified Diff + 8 KiB budget plan, apply, list, revoke
agent-memory rule list [--target global_agents|project_agents] [--format human]
agent-memory rule plan --from-json .\rule.json [--supersedes <rule_id>...] [--format human]
agent-memory rule plan --revoke <rule_id> [--format human]
agent-memory rule apply --from-json .\rule.json --approval-ref <ref> [--supersedes <rule_id>...]
agent-memory rule revoke <rule_id> --approval-ref <ref>

# Codex immutable runtime setup & health check
agent-memory setup [--apply] [--global-rules-source <dir>]
agent-memory doctor
```

JSON responses use `agent_memory_result_v1` (`0` = success/noop, `1` = error); pass `--format human` for concise terminal output with Unified Diff and `x / 8,192 B` budget bar. Compatibility aliases `instructions sync`, `rule preview`, and `rule deploy` remain supported.

## Install & Upgrade

### 1. From verified immutable GitHub Release (recommended)

Install the Core wheel directly from the immutable `v2.0.0` GitHub Release (verify `SHA256SUMS` first):

```powershell
python -m pip install .\agent_memory_sidecar-2.0.0-py3-none-any.whl
agent-memory setup --apply
agent-memory doctor
```

Or use the single-source thin installer bundled in the repository / plugin:

```powershell
python -B plugins/agent-memory-sidecar/skills/agent-memory-bootstrap-anchor/scripts/install.py bootstrap --version v2.0.0 --apply
```

### 2. Native host discovery manifests (cold-start thin anchor)

```powershell
# Codex
codex plugin marketplace add lly-personal/agent-memory-sidecar --ref v2.0.0
codex plugin add agent-memory-sidecar@agent-memory

# Pi
pi install git:github.com/lly-personal/agent-memory-sidecar@v2.0.0

# Claude Code
claude plugin marketplace add https://github.com/lly-personal/agent-memory-sidecar.git#v2.0.0
claude plugin install agent-memory-sidecar@agent-memory --scope user
```

Existing `v0.5–v0.8` workstations keep the same Core v1 seven-table SQLite schema and upgrade directly with zero database migration. If an interrupted transaction (`transactions/` or `instruction-sync-recovery.json`) is present, `setup` and `doctor` fail closed and retain all files. Pre-Core-v1 (`< v0.3.0`) stores must upgrade through immutable `v0.8.0` first.

## Verification & Release

```powershell
# Isolated source checks
$env:PYTHONPATH='src'
$env:PYTHONDONTWRITEBYTECODE='1'
python -B -m unittest discover -v
python -B scripts/check_doc_links.py
python -B scripts/sync_release_versions.py --check
git diff --check

# Installed Codex self-contained entry check (no PYTHONPATH)
Remove-Item Env:PYTHONPATH -ErrorAction SilentlyContinue
python -B -S "$env:USERPROFILE\.codex\skills\agent-memory\scripts\agent-memory.py" doctor
```

Maintainers qualify clean commits with `scripts/sync_release_versions.py --check`, `scripts/verify_release_sandbox.py`, and `.github/workflows/release-candidate.yml`, then promote the attested CI draft via `scripts/publish_release.py` (`download-draft` / `inspect` / `apply`; [release-promotion-v1](specs/release-promotion-v1.md)).

See [docs/user-guide.zh.md](docs/user-guide.zh.md), [SECURITY.md](SECURITY.md), [PRIVACY.md](PRIVACY.md), [THREAT_MODEL.md](THREAT_MODEL.md), and [CONTRIBUTING.md](CONTRIBUTING.md).
