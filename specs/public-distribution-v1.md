# Agent Memory Public Distribution v1 (v4.0 Slimmed Immutable Lane)

Status: Accepted
Owner: project_docs
Updated at: 2026-12-07

## Product boundary

Public releases built from clean, tagged public `main` ship minimal, verifiable artifacts:

1. `agent_memory_sidecar-<version>-py3-none-any.whl` and `agent_memory_sidecar-<version>.tar.gz` — pure-stdlib Core CLI plus the single-source `skills/lly-memory/` skill bundled directly via `pyproject.toml`.
2. `release-manifest.json` (`agent_memory_public_release_manifest_v1`) and `SHA256SUMS` — commit-bound SHA-256 verification metadata with GitHub Actions build provenance attestation.

Private Owner contents, runtime state files, credentials, and local host paths are never inputs to release artifacts.

## Release verification and immutable promotion

`scripts/build_release_artifacts.py` requires clean `HEAD`, matching versions across `pyproject.toml`, `__init__.py`, `skills/lly-memory/SKILL.md`, plugin manifests, `COMPATIBILITY.md`, `CHANGELOG.md`, and `README.md`, builds the wheel and sdist, verifies both wheel install and self-contained `python -B -S` installed-skill execution inside a clean temp venv, and writes `release-manifest.json` and `SHA256SUMS`.

Tag CI (`.github/workflows/release-artifacts.yml`) creates an attested Draft Release on GitHub; after verifying assets, the maintainer publishes the immutable release (`gh release edit <tag> --draft=false`).

## Single-source thin cold-start anchor

`plugins/agent-memory-sidecar/skills/agent-memory-bootstrap-anchor/scripts/install.py` (`<=200` lines, stdlib only) verifies the immutable GitHub Release (`isDraft=false`, `isImmutable=true`, tag/commit, `SHA256SUMS`, `release-manifest.json`, and wheel SHA-256) before installing the wheel and running `agent-memory setup --apply`.

## Evidence and gates

`public_export_blocked -> public_artifact_verified -> public_install_verified -> public_published -> public_active` remain strictly separated facts; no lower state proves natural user adoption.
