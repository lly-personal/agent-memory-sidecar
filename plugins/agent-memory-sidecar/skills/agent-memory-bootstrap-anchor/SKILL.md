---
name: agent-memory-bootstrap-anchor
description: Install Agent Memory from a verified immutable GitHub Release or run four-host L1 global instruction sync when the user says “同步并部署本机 Agent Memory”. Use only for explicit installation, cold start, upgrade, or global instruction sync; not ordinary project work.
---

# Agent Memory Thin Cold-Start Anchor (v2)

Single-source cold-start entry exposed by Codex, Claude Code, and Pi. It never embeds Core logic or acts as a behavior Owner.

## Prerequisite

Requires Python 3.11+ and an authenticated GitHub CLI (`gh`, supporting the `isImmutable` Release field).

## 1. Install or upgrade from verified immutable Release

Run from this skill directory:

- **Codex workstation (L1 sync + Codex L3)**:
  ```sh
  python -B scripts/install.py bootstrap --apply
  ```
- **Pi, Claude Code, or Antigravity only (L1 sync only — never installs Codex Hooks)**:
  ```sh
  python -B scripts/install.py bootstrap --apply --l1-only
  ```

Pass `--version vX.Y.Z` for an explicit tag, or `--global-rules-source <clean-git-dir>` on Codex when binding a private canonical `global/AGENTS.md` repository. `install.py` verifies `isDraft=false`, `isPrerelease=false`, `isImmutable=true`, remote tag->commit resolution, `SHA256SUMS`, `release-manifest.json`, and the manifest-selected wheel SHA-256 before installing Core. On `release_resolution_blocked`, stop immediately without falling back to a branch or unverified checkout. On `installed_setup_failed`, inspect the returned `detail` (for example, `migration_required` with `upgrade_bridge: "v0.8.0"`, or `pending_transaction_present`) without deleting originals.

## 2. Four-host L1 global instruction sync

Invoke through Python so `Scripts/` on `PATH` is never required:

1. Preview: `python -B -m agent_memory_sidecar sync --dry-run` (pass `--source`, `--codex-home`, `--pi-agent-dir`, `--claude-home`, `--antigravity-home` explicitly for first enrollment; Claude `CLAUDE.md` and Antigravity `01/02` `<= 24,000 B` rules always require explicit enrollment).
2. Apply only after reviewing the plan: `python -B -m agent_memory_sidecar sync --apply --plan-hash <returned-plan-hash>`.
3. For authorized Claude or Antigravity exit: use `--unenroll-claude` or `--unenroll-antigravity` (preview -> approve -> `--apply --plan-hash`).

Report source commit, per-host updated/unchanged readback, required session reload, and that other devices and model adoption remain unverified. Never install Codex Hooks on Pi, Claude Code, or Antigravity.
