# Agent Memory Public Distribution v1 (v2.0 Slimmed Lane)

Status: Accepted
Owner: project_docs
Updated at: 2026-12-04

## Product boundary

Public distribution has two explicit artifacts built from clean, tagged public `main`:

1. `agent-memory-sidecar` wheel and sdist contain Core only: the pure-stdlib Python package and CLI (`agent-memory`).
2. `agent-memory-portable-<version>.zip` contains the Core wheel/sdist, the single-source thin Anchor plugin (`plugins/agent-memory-sidecar/`), native host discovery manifests (`.agents/plugins/marketplace.json`, `.claude-plugin/marketplace.json`, `package.json`), active public specifications, `COMPATIBILITY.md`, `LICENSE`, and the commit-bound `source-manifest.json`.

Private Owner contents, runtime Stores, Host Profiles, credentials, and local host paths are never inputs to either artifact.

## Source manifest

`agent_memory_source_manifest_v1` has exact top-level fields `contract_version`, `distribution`, `sidecar`, `canonical_owner` (`null` in public releases). Each source object has `remote`, `ref`, and full 40-hex `commit`.

## Release verification and immutable promotion

`scripts/build_release_artifacts.py` requires clean `HEAD`, tracked `PUBLIC_AUTHORITY.json` (`public_active` with `v0.3.0` as ancestor), matching `pyproject.toml` / `__init__.py` / plugin manifest / `COMPATIBILITY.md` / `CHANGELOG.md` versions, reproducible wheel/sdist builds, clean venv wheel/sdist and `-B -S` installed-Skill smoke checks, portable archive verification, SPDX SBOM, `release-manifest.json`, and `SHA256SUMS`.

Tag CI stops at a verified attested draft. `scripts/publish_release.py` (`download-draft` -> `inspect` -> `apply`) is the sole `draft -> immutable` promotion transition ([release-promotion-v1.md](release-promotion-v1.md)).

## Single-source thin cold-start anchor

`plugins/agent-memory-sidecar/skills/agent-memory-bootstrap-anchor/` is the sole cold-start skill exposed uniformly by Codex Marketplace, Claude Code Marketplace, and the root Pi `package.json`. Its `scripts/install.py` (`<=200` lines, stdlib only) verifies the immutable GitHub Release (`isDraft=false`, `isImmutable=true`, tag/commit, `SHA256SUMS`, `release-manifest.json`, and wheel SHA-256) before installing Core or invoking `agent-memory setup` / `sync`. It fails closed (`release_resolution_blocked`) rather than falling back to floating branches or unverified local paths.

## Compatibility

`release-manifest.json` records `versions: {core, plugin}` matching `COMPATIBILITY.md`. Retired `bootstrap` and `scout` components are no longer shipped in v2.0 (`v0.8.0` remains the immutable historical anchor).

## Evidence and gates

`public_export_blocked -> public_artifact_verified -> public_install_verified -> public_published -> public_active` remain strictly separated facts; no lower state proves a higher state or natural user adoption.
