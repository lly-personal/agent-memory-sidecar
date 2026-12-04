# Threat model

## Trust boundary

Core provides deterministic scope, target-identity, physical-containment, exclusive-lock compare-and-swap (`lock_paths` + `plan_hash`), atomic multi-target write, and bounded-capacity (`1,024 B` per rule, `8,192 B` managed block, `<= 24,000 B` Antigravity split) guards. The Agent remains responsible for semantic interpretation and presenting `rule plan`'s Unified Diff and budget bar for explicit foreground user confirmation before calling `rule apply` or `rule revoke`.

Under a single-user workstation where the Agent already executes under the same OS user UID (`full-access` / `approval=Never`), local SQLite databases and per-turn shell hooks cannot isolate a rogue or Autonomous same-UID process ([ADR 0086](docs/decisions/0086-v3-four-host-isomorphic-convergence.zh.md)). Core therefore relies on deterministic filesystem locks, exact preimage `plan_hash` verification, hard byte budgets, secret-redacted workspace-scoped session digests, and Git version-control rollback rather than per-turn SQLite event ledgers.

## Defended threats

- concurrent cooperating writers overwriting an approved revision (`lock_paths()` + under-lock `before_sha256` / `plan_hash` verification);
- mutation of a drifted target, shadowed target (`AGENTS.override.md`), or out-of-parity enrolled host file;
- silent truncation of Antigravity global rules above `24,000` bytes;
- partial writes across canonical `global/AGENTS.md` and enrolled local host projections (protected by crash-recovery journals);
- symlink, junction, reparse-point, hardlink, or ancestor-alias traversal for instruction targets, skills, and sync state;
- cross-workspace session leakage or credential echoing in `agent-memory digest`;
- release source drift between repository, ref, and commit, or accidental inclusion of private files in public artifacts.

## Out of scope

A same-UID process that ignores `lly-memory` workflow rules or writes directly to files without calling `agent-memory`, or an administrator/process that replaces the interpreter, Git executable, or OS trust store, is outside the in-process technical boundary and is governed by host permissions and Git history rollback. Public release, adoption, and product effectiveness require separate evidence.
