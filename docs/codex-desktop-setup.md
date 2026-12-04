# Codex Desktop Setup — Agent Memory v2.0

- Status: active reference (see [`README.md`](../README.md) and [`COMPATIBILITY.md`](../COMPATIBILITY.md) for current release versions and four-host boundaries)
- Owner layer: project_docs
- Last verified: 2026-12-04
- Evidence: [Core v1 contract](../specs/agent-memory-core-v1.md)、[Public distribution v1](../specs/public-distribution-v1.md)、[ADR 0085](decisions/0085-v2-ablation-and-core-convergence.zh.md)

## Released consumer path

Codex Desktop users register the tagged public Marketplace and install the single-source thin Anchor plugin:

```powershell
codex plugin marketplace add lly-personal/agent-memory-sidecar --ref v2.0.0
codex plugin add agent-memory-sidecar@agent-memory
```

Restart Desktop and start one new task, then send `同步并部署本机 Agent Memory` (requires Python 3.11+ and an authenticated `gh` CLI).
The thin Anchor (`plugins/agent-memory-sidecar/skills/agent-memory-bootstrap-anchor/scripts/install.py`) resolves the latest stable immutable Release (or an explicit `--version`), verifies `isDraft=false`, `isPrerelease=false`, `isImmutable=true`, remote tag->commit resolution, `SHA256SUMS`, `release-manifest.json`, and the manifest-selected wheel SHA-256, then installs Core and runs `setup --apply` + `doctor`. On Pi, Claude Code, or Antigravity (L1-only hosts), pass `--l1-only` so Codex Hooks are never installed.

The installed Agent Memory Skill includes its own daily Core command entry under `$CODEX_HOME/skills/agent-memory/scripts/agent-memory.py` (`{rule, doctor}` only, invoked via `python -B -S` with no external `PYTHONPATH` or `site-packages`).

Core-only consumers can also install a verified Release wheel directly and run:

```powershell
python -m pip install --no-deps --upgrade .\agent_memory_sidecar-2.0.0-py3-none-any.whl
python -B -m agent_memory_sidecar setup
python -B -m agent_memory_sidecar setup --apply
python -B -m agent_memory_sidecar doctor
```

Preview performs no writes. Apply builds a deterministic content-addressed zipapp, installs the canonical Skill preserving inherited Windows ACLs, updates the two Hook entries (`UserPromptSubmit` and `SessionStart(compact)`), binds the runtime installation, and verifies exact hashes and Store integrity.

If a complete global instruction source is available as a separately selected, clean, commit-bound private checkout:

```powershell
python -B -m agent_memory_sidecar setup --apply --global-rules-source <owner-checkout>
```

## Contributor path

Contributors clone this public repository, work on a topic branch, and may use an editable install only for development:

```powershell
python -m pip install -e .
python -B -m agent_memory_sidecar setup
```

Editable setup is not the released consumer acceptance path. Before a pull request, run the full checks in [CONTRIBUTING.md](../CONTRIBUTING.md).

## Installed Hooks

- `UserPromptSubmit`: captures a bounded envelope and prompt hash, then emits only the pure opaque ingress anchor `approval_ref=user_prompt:<event_id>` (`<= 48 B`, zero per-turn discovery prompt prose).
- `SessionStart` with matcher `^compact$`: read-only re-emits the same opaque anchor for the current session, scope, and prompt event.

Other `SessionStart` sources and `PostCompact` are no-op. Hooks do not inspect prompt semantics, persist proposal bodies, approve rules, query native Memories, or render UI. Both invoke the installed `.pyz`; editing the checkout cannot change the live Hook runtime.

## Legacy pre-Core-v1 Store (`< v0.3.0`, two-hop bridge via `v0.8.0`)

Existing `v0.5–v0.8` Core v1 Stores upgrade to `v2.0` with zero migration. If an offline machine still has a pre-Core-v1 (`< v0.3.0`) Store, v2.0 `setup` fails closed with `migration_required` and `upgrade_bridge: "v0.8.0"`. Complete the Core v1 cutover using the immutable `v0.8.0` release first, then upgrade to `v2.0`:

```powershell
# Step 1 (on immutable v0.8.0):
python -B -m agent_memory_sidecar maintenance core-cutover --dry-run
python -B -m agent_memory_sidecar maintenance core-cutover --apply --plan-hash <hash> --approval-ref <current-ref>

# Step 2 (upgrade to immutable v2.0.0):
python -B plugins/agent-memory-sidecar/skills/agent-memory-bootstrap-anchor/scripts/install.py bootstrap --version v2.0.0 --apply
```

## What doctor proves

Doctor performs a strictly read-only inspection verifying:

- no pending rule (`transactions/`) or sync (`instruction-sync-recovery.json`) recovery journals;
- exactly seven Core tables, schema fingerprint, FK and SQLite integrity;
- artifact content hash and immutable path;
- exact Hook commands, interpreter availability, and compact matcher;
- installed Skill checksum;
- global source/target complete-file parity when configured.

It does not prove that Desktop invoked a Hook, that a model followed a rule, or that continuity survived a new task. Those require real Desktop acceptance.
