# Contract index

- `agent-memory-core-v1.md` owns the active Core runtime, rule-revision, ingress-anchor, and Store schema contract (updated for v2.0 ablation under ADR 0085).
- `global-instruction-sync-v1.md` owns on-demand whole-document L1 distribution (`agent-memory sync` / `instructions sync`) to enrolled Codex, Pi, Claude Code, and Antigravity hosts.
- `public-distribution-v1.md` owns the active public release-artifact and single-source thin-anchor contract.
- `public-authority-cutover-v1.md` owns the active engineering-authority epochs and steady-state public development boundary.
- `release-promotion-v1.md` owns the deterministic inspect/apply transition from a verified draft to an attested immutable Release.

Retired historical contracts (`global-owner-scout-delivery-v1.md`, `workstation-reconcile-v2.md`, `source-authority-cutover-v2.md`) were removed in v2.0 (see [ADR 0085](../docs/decisions/0085-v2-ablation-and-core-convergence.zh.md)); immutable tag `v0.8.0` preserves their historical implementation and specifications.
