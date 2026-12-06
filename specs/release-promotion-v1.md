# Agent Memory Release Promotion v1 (v4.0 Slimmed Immutable Lane)

Status: Accepted
Owner: project_docs
Updated at: 2026-12-07

## Promotion flow

1. Push clean `v<version>` tag on `main` (matching `pyproject.toml`, `__init__.py`, `SKILL.md`, plugin manifests, `COMPATIBILITY.md`, and `CHANGELOG.md`).
2. `.github/workflows/release-artifacts.yml` runs `scripts/build_release_artifacts.py` (verifying sdist `_skill_bundle`, isolated venv wheel install, `-B -S` installed-skill smoke, `release-manifest.json`, and `SHA256SUMS`), attaches GitHub build provenance attestation (`actions/attest-build-provenance`), and creates a GitHub Draft Release.
3. After verifying CI completion and asset checksums, the authorized maintainer publishes the immutable release directly via `gh release edit <tag> --draft=false` (retiring the legacy 529-line `scripts/publish_release.py` ceremony per [ADR 0087](../docs/decisions/0087-v4-same-uid-ablation-and-low-friction-convergence.zh.md)).
4. Cold-start installers (`plugins/agent-memory-sidecar/skills/agent-memory-bootstrap-anchor/scripts/install.py`) verify `isDraft=false`, `isPrerelease=false`, `isImmutable=true`, tag-to-commit identity, `SHA256SUMS`, `release-manifest.json`, and exact wheel version before installing.
