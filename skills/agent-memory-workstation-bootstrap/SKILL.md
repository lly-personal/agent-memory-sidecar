---
name: agent-memory-workstation-bootstrap
description: Synchronize and materialize portable Agent Memory capability from a commit-bound Sidecar source and an optional private Global Owner, install the explicit interactive Project Scout, and reconcile local Codex workstation state. Use for “同步并部署本机 Agent Memory”, workstation migration, or consumer verification.
---

# Agent Memory Workstation Bootstrap

## Contract

- Skill version: `2.7.0`
- Modes: `inspect`, `verify_consumer` (`apply_enrollment` / Scheduled Scout retired per ADR 0084)
- Deployment pack: `agent_memory_workstation_deployment_pack_v4`
- Reference: [references/contracts.md](references/contracts.md)

Never collapse these six separate facts:
1. **desired bundle identity** (verified Release binding Core, Plugin, Bootstrap, Scout, commit, and content hashes);
2. **observed distribution** (Codex JSON state + physical Marketplace/Plugin readback);
3. **source synchronization** (clean managed Sidecar and optional canonical Owner snapshots under `CODEX_HOME`);
4. **host materialization** (Core, global binding, Bootstrap, Scout, and Doctor verified on this host);
5. **consumer scope** (read-only check that Desktop projects have no conflicting product Skills);
6. **consumer adoption** (automatic loading, natural use, and actual experience require separate observation).

## Global-standard synchronization (Codex, Pi, Claude Code or Antigravity)

For `同步并部署本机 Agent Memory` requests updating global standards, resolve the immutable Release first, then invoke `scripts/sync_instructions.py` from that verified portable bundle. This lane synchronizes enrolled Codex/Pi/Claude Code/Antigravity targets without installing Codex Hooks or enumerating projects. Claude and Antigravity require an observed `--claude-home` / `--antigravity-home` and separate enrollment authorization (never enroll from directory presence). Antigravity splits the projection into `rules/01-global-charter.md` + `02-confirmed-rules.md` (`<= 24,000` bytes each). Before downgrading to an older sync runtime, an authorized exit uses the same verified wrapper's `--unenroll-claude` or `--unenroll-antigravity` preview/apply path with removal readback. Do not route Pi/Claude/Antigravity instruction sync through `workstation-reconcile`.

## Mode: `inspect`

1. Establish the cold-start source from the verified portable bundle's root `source-manifest.json` (never default to a floating branch or checkout alone; auth failure ends as `source_sync_blocked`).
2. Run `python -B scripts/managed_sources.py workstation-reconcile --dry-run --codex-home <active-codex-home> --source-manifest <resolved-source-manifest> --release-manifest <resolved-release-manifest>`:
   - fresh installs, same-source ref/version repairs, and `noop` are covered by the deployment request;
   - Sidecar or Marketplace source identity replacement requires `render-reconcile-plan`, one confirmation, another dry-run, and applying only the fresh hash;
   - an explicitly disabled Plugin blocks reconcile (never silently enable it);
   - `canonical_owner=null` preserves a clean existing Owner only when checkout and Core binding root/commit match exactly (one-sided, dirty, or mismatched Owner fails closed).
3. Run exact-hash `workstation-reconcile --apply`. The source-cutover transaction owns Marketplace/Plugin compensation, Core setup, global Owner binding, Doctor, atomic Bootstrap/Scout installation, and exact readback before releasing rollback state. Validate Bootstrap `2.7.0`, Scout `5.21.0`, and every desired identity. Result `reload_required` proves host materialization, not model adoption or project-level Skill parity.
4. If the user also requested verification, continue directly into `verify_consumer` in this same task; otherwise finish without requesting a new chat or acceptance run.
5. Validate and render `agent_memory_workstation_deployment_pack_v4` via `python -B scripts/managed_sources.py render-pack` and return the Chinese Markdown, reporting all six layers separately.

## Mode: `verify_consumer`

Enter when the user asks to verify consumers (same request or follow-up). Bind the target host and read its Codex Desktop project inventory (another host cannot substitute). Write only ephemeral `agent_memory_desktop_project_inventory_v1` inside a fresh mode-0700 directory, run `workstation-reconcile --verify-consumer --desktop-project-inventory <inventory>` against the same Resolver output, and delete the temporary directory afterward.

This read-only check requires an exact no-op plan, re-observes managed sources, Core runtime, Owner parity, Doctor, installed Skill bytes, distribution identities, and effective project candidates via native `skills/list` (`forceReload=true`). Bootstrap and Scout each need one matching enabled entry; Engineering Contract Review groups Plugin-qualified and standalone names (managed Plugin entry must exist at expected cache path; explicit disable is preserved and reported; duplicate enabled copies drift). `consumer_scope_drift` or `consumer_scope_bounded` never authorizes mutating a project checkout. Entry checks never run Scout or prove automatic loading or natural adoption.

## Fixed boundaries

- The Anchor and plugin are distribution surfaces, not behavior Owners.
- Managed source snapshots are host-local, clean, and replaceable; active project checkouts remain user-owned.
- Local project IDs, paths, task history, and unconfirmed Review Packs never travel across hosts.
- Never add a fixed project allowlist, database, transcript parser, automatic Owner write, or second behavior Owner.
- `canonical_owner=null` is the supported public Core profile (project rules and Doctor remain available while global parity stays explicitly unavailable until a separate Owner source is supplied).
