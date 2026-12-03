---
name: agent-memory-bootstrap-anchor
description: Synchronize global instructions across enrolled local Codex, Pi, Claude Code and Antigravity, or restore Agent Memory workstation capability, from a verified immutable release when the user says “同步并部署本机 Agent Memory”. Use for explicit synchronization, cold start or migration; not ordinary project work.
---

# Agent Memory Bootstrap Anchor

This is a cold-start distribution anchor, not the Bootstrap implementation and not a behavior Owner.

When the user says `同步并部署本机 Agent Memory`, resolve the immutable Release first (step 1 below), then choose the requested lane:
- **Global-standard synchronization** (Codex, Pi, Claude Code, Antigravity): use the Instruction lane (default when an Owner already exists; never install Codex Hooks/Scout for Pi/Claude/Antigravity instruction sync).
- **Full Codex workstation installation / migration**: use the Workstation lane.

## Step 1: Resolve verified immutable Release

Run `python -B scripts/resolve_release.py --output <new-path-under-a-temporary-parent>` (pass `--version <vX.Y.Z>` when explicitly requested). It must return `agent_memory_release_resolution_v1 / verified` after validating immutable Release, tag/commit, asset digests, `SHA256SUMS`, manifests, and portable bundle. On `release_resolution_blocked`, stop without falling back to a branch, checkout, or guessed asset. Never render or persist `GITHUB_TOKEN`/`GH_TOKEN`.

## Instruction lane (Codex, Pi, Claude Code, Antigravity)

1. Run `python -B <portable_root>/.agents/skills/agent-memory-workstation-bootstrap/scripts/sync_instructions.py --portable-root <portable_root>` to preview all enrolled hosts (never use an ambient installed Core or checkout script).
2. For first enrollment, pass observed `--codex-home` / `--pi-agent-dir` / `--claude-home` / `--antigravity-home` and `--source`. Claude (`CLAUDE.md`) and Antigravity (`rules/01-global-charter.md` + `02-confirmed-rules.md`, hard `<= 24,000` bytes each) require explicit enrollment authorization — never enroll from directory presence.
3. On clean preview, repeat with `--apply --plan-hash <returned-plan-hash>`. Drift, override, or unpublished edits fail closed without a force flag. First-time nonempty divergence requires showing the exact diff, explicit replacement confirmation, and `--adopt-existing HOST=SHA256`.
4. For authorized Claude/Antigravity exit before runtime downgrade, use `--unenroll-claude` or `--unenroll-antigravity` on the verified wrapper (preview -> approve -> fresh `--plan-hash` apply -> readback).
5. Report in Chinese: source commit, per-host updated/unchanged status, required session refresh, and that other devices and model adoption remain unverified. Stop here without falling into workstation install.

## Workstation lane (full Codex capability)

1. From `<portable_root>`, run `managed_sources.py workstation-reconcile --dry-run` with resolved `source-manifest.json` and `release-manifest.json` for active `CODEX_HOME`. Fresh installs and same-source repairs proceed; Sidecar/Marketplace identity replacement requires `render-reconcile-plan`, one confirmation, a fresh dry-run, and exact-hash apply. Explicitly disabled Plugins, dirty sources, or Owner ambiguity fail closed.
2. Run `workstation-reconcile --apply` and return its Chinese Deployment Pack v4 (`reload_required` proves host materialization, not session loading or adoption).
3. If the user also requested verification, continue immediately with Bootstrap's read-only `verify_consumer` mode (`workstation-reconcile --verify-consumer`) reusing the same Resolver output (`ready` covers installation and project scope only).

## Fixed boundaries

- Checkouts and Marketplace entries are discovery surfaces, not public install authority.
- Never delegate to an already-installed older Bootstrap before resolving the selected Release.
- Never ask for local paths, Codex project IDs, project lists, model/Speed overrides, or retired Scheduled settings; never write Host Profiles or claim task history/adoption synchronized across hosts.
- `canonical_owner=null` preserves an existing clean Owner only when managed checkout and Core binding root/commit match exactly; otherwise fails closed.
