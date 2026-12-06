---
name: agent-memory-bootstrap-anchor
description: Cold-start installer verifying an immutable Agent Memory GitHub Release before installing Core and the shared four-host lly-memory Skill, or running global instruction sync when the user says “同步并部署本机 Agent Memory”. Not for daily coding or rule tasks (use lly-memory).
---

# Agent Memory Thin Cold-Start Anchor (v4)

Single-source cold-start entry for fresh workstations. Once `agent-memory setup --apply` completes, daily usage runs through the shared four-host `lly-memory` Skill (`~/.agents/skills/lly-memory` + `~/.claude/skills/lly-memory`), with zero per-turn hooks or SQLite state.

## Prerequisite

Requires Python 3.11+ and an authenticated GitHub CLI (`gh`, supporting the `isImmutable` Release field).

## 1. Install or upgrade from verified immutable Release

Run from this skill directory:

```sh
python -B scripts/install.py bootstrap --apply [--global-rules-source <clean-git-dir>]
```

Pass `--version vX.Y.Z` for an explicit tag, or `--l1-only` to install the Core wheel without running `setup --apply`. `install.py` verifies `isDraft=false`, `isPrerelease=false`, `isImmutable=true`, remote tag->commit resolution, `SHA256SUMS`, `release-manifest.json`, and the wheel SHA-256 before installing Core. On `release_resolution_blocked`, stop immediately without falling back to a branch or unverified checkout.

## 2. Four-host global instruction sync

1. Preview: `python -B -m agent_memory_sidecar sync --dry-run` (pass `--source`, `--codex-home`, `--pi-agent-dir`, `--claude-home`, `--antigravity-home` explicitly for first enrollment; Claude `CLAUDE.md` and Antigravity `01/02` `<= 24,000 B` rules always require explicit enrollment).
2. Apply only after reviewing the plan: `python -B -m agent_memory_sidecar sync --apply --plan-hash <returned-plan-hash>`.
3. For authorized Claude or Antigravity exit: use `--unenroll-claude` or `--unenroll-antigravity` (preview -> approve -> `--apply --plan-hash`).

Report source commit, per-host updated/unchanged readback, required session reload, and that other devices and model adoption remain unverified.
