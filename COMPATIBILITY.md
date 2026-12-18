# Component Compatibility

| Release lane | Core | Plugin | Bootstrap | Scout | Review Pack | Python |
|---|---:|---:|---:|---:|---:|---|
| v4.1.3 | 4.1.3 | 4.1.3 | retired | retired | retired | 3.11–3.13 |
| v4.1.2 | 4.1.2 | 4.1.2 | retired | retired | retired | 3.11–3.13 |
| v4.1.1 | 4.1.1 | 4.1.1 | retired | retired | retired | 3.11–3.13 |
| v4.1.0 | 4.1.0 | 4.1.0 | retired | retired | retired | 3.11–3.13 |
| v4.0.2 | 4.0.2 | 4.0.2 | retired | retired | retired | 3.11–3.13 |
| v4.0.1 | 4.0.1 | 4.0.1 | retired | retired | retired | 3.11–3.13 |
| v4.0.0 | 4.0.0 | 4.0.0 | retired | retired | retired | 3.11–3.13 |
| v3.0.0 | 3.0.0 | 3.0.0 | retired | retired | retired | 3.11–3.13 |
| v2.0.0 | 2.0.0 | 2.0.0 | retired | retired | retired | 3.11–3.13 |
| v0.8.0 | 0.8.0 | 1.13.0 | 2.7.0 | 5.21.0 | v8 | 3.11–3.13 |
| Historical rollback | 0.2.0 | n/a | n/a | n/a | n/a | See tag |

The Python wheel/sdist contain Core only. A row is publishable only when the release manifest, package metadata, Plugin manifest, Skill contracts, archive names, and installed-runtime smoke agree. `requires-python >=3.11` expresses install eligibility; the table records the Python versions actually CI-tested (newer Python versions are not claimed formally supported until tested in CI). Retired v0.3.0–v0.7.7 Scout/Bootstrap compatibility rows and release notes remain in Git history and tag `v0.8.0` (note: unpublished tags `v0.3.4`, `v0.3.6`, and `v0.7.3` remain non-installable).

Core 2.0.0 and Plugin 2.0.0 execute ADR 0085 ablation and UX convergence: retire `global-owner-scout`, `agent-memory-workstation-bootstrap`, `engineering-contract-review`, `scripts/deploy_multihost.py`, `core_cutover.py`, duplicate `.agents/skills/agent-memory-bootstrap-anchor`, passive `AMBIENT_V4` per-turn prompt injection, `proposal` CLI ceremonies, and 32-hex `selection_token` Scout bundles; elevate L1 multi-host sync to top-level `agent-memory sync` (keeping `instructions sync` alias); converge L3 Codex-only commands to `rule list | plan | apply | revoke` with Unified Diff + 8 KiB budget bars and `--format human|json`; slim Codex ingress hook to `<=48 B` pure `approval_ref`; preserve the Core v1 seven-table SQLite schema unchanged for zero-migration Windows/macOS upgrades; add read-only dirty-journal preflight checks in `setup` and `doctor`; and replace dual 488-line resolvers with one `<=200`-line single-source `install.py` thin anchor. Pre-Core-v1 (`< v0.3.0`) stores upgrade via immutable `v0.8.0` first. Natural-use adoption rows remain separate from engineering release gates.

Core 3.0.0 and Plugin 3.0.0 execute ADR 0086 first-principles ablation and four-host isomorphic convergence (superseding ADR 0083's Codex-only L3 lockout): retire the seven-table SQLite `CoreDatabase`, `authorization.py`, `runtime_hook.py`, `runtime_ledger.py`, `runtime_package.py` (`.pyz`), and per-turn Codex `UserPromptSubmit`/`compact` hooks; open `agent-memory rule list | plan | apply | revoke` equally across Codex, Pi, Claude Code, and Antigravity using deterministic `--plan-hash` verification under `lock_paths()` exclusive file locks; decouple `editable_source_root` from remote sync snapshots in `instruction-sync.json` (`global_instruction_sync_v2`) while atomically updating `editable_source_root/global/AGENTS.md` and all enrolled local host targets together; add bounded read-only `agent-memory digest --workspace <dir>` for cross-host session retrospection and six-outcome owner routing; and ship the shared four-host on-demand Skill `lly-memory` (`~/.agents/skills/lly-memory` + `~/.claude/skills/lly-memory`) with safe legacy Store/Hook decommission in `setup --apply`.

Core 4.0.0 and Plugin 4.0.0 execute ADR 0087 deep same-UID ablation, semantic-slug identity, and four-host recall convergence: consolidate Core into six stdlib modules (`fs_safe`, `rules`, `sync`, `digest`, `setup`, `cli`) with single-source `skills/lly-memory/` packaging and slimmed release tooling; introduce edit-stable semantic rule slugs while remaining 100% compatible with existing `rule_<12hex>` entries and `global_instruction_sync_v2`; scope rule drift checks to the managed block and allow `--yes` confirmation after Diff review (retaining optional `--plan-hash`); switch `sync` to zero-clone `git fetch`/`git show` with 3-state hash drift guards; fix cross-worktree Codex, workspace-first Pi/Claude, and T3/CLI Antigravity `digest` recall + boilerplate stripping; and add read-only `agent-memory audit`. Pre-v3 SQLite upgrades bridge through immutable `v3.0.0`.

## Core User Journey Status (Anti-Snowball Freeze Gate)

| Journey | Status | Last Real Evidence | Freeze Rule |
|---|---|---|---|
| 显式记住与归并（四宿主同构 L3） | `UNVERIFIED_SINCE v0.5.4` | `v4.0.0` semantic-slug & low-friction ablation pass; natural multi-host UX pending | Only bugfixes and burden reduction allowed until observed naturally |
| 被动建议与确认 | Retired (`v2.0.0`, ADR 0085) | Retired by user decision B1 (`v0.8.0` historical anchor) | Passive per-turn ambient discovery retired |
| 真实撤销与新任务生效（四宿主同构 L3） | `UNVERIFIED_SINCE v0.5.4` | `v4.0.0` low-friction revoke & atomic projection pass; natural multi-host UX pending | Only bugfixes and burden reduction allowed until observed naturally |
| 按需会话复盘与六态分流（`lly-memory` / `digest` / `audit`） | `UNVERIFIED_SINCE v3.0.0` | `v4.0.0` 4-host cross-worktree recall & T3 Antigravity fix; natural daily UX pending | No new wire schemas while unverified `>= 2` releases |

- **Freeze Policy**: Allowed active states are strictly `VERIFIED_NATURAL`, `REJECTED`, and `UNVERIFIED_SINCE <ver>`. Whenever any active journey is `REJECTED` or unverified across `>= 2` releases, new `*_vN` contracts on that surface are frozen (bugfixes and user-authorized cognitive-burden / state-machine ablations such as ADR 0086 and ADR 0087 remain allowed) until natural use produces same-identity evidence. Never ask the user to perform artificial acceptance drills solely to unfreeze a row.

## Multi-Host Isomorphic Capability Matrix (ADR 0087)

| Surface | Capability | Codex | Pi | Claude Code | Antigravity |
|---|---|---|---|---|---|
| **Sync** | Zero-clone global instruction sync (`agent-memory sync`) | Active (`~/.codex/AGENTS.md`) | Active (`~/.pi/agent/AGENTS.md`) | Active (explicit opt-in `~/.claude/CLAUDE.md`) | Active (explicit opt-in `config/rules/01-global-charter.md` + `02-confirmed-rules.md`, `<= 24 KB` each) |
| **Digest & Audit** | Cross-worktree session digest & rule health audit (`digest` + `audit`) | Active (incl. worktrees) | Active (workspace-first + `/tree` walk) | Active (workspace-first) | Active (T3/CLI real brains + native T3 MCP) |
| **Rule** | Semantic-slug Diff planning, low-friction apply & revoke (`rule list/plan/apply/revoke`) | Active (single lock + Diff) | Active (single lock + Diff) | Active (single lock + Diff) | Active (single lock + `<= 24 KB` guard) |

- **ADR 0087 Governance Boundary**: Under the single-user same-UID threat model, explicit foreground user confirmation over Unified Diff and `8,192 B` budget bar pairs with single-file exclusive locking, section-scoped preimage hashing, atomic `os.replace`, symlink rejection, and Git rollback.
- **Historical Anchors (ADR 0085, ADR 0086 & ADR 0087)**: `v3.0.0` is the immutable upgrade bridge for pre-v3 SQLite/Hook installations; `v2.0.0` is the final SQLite/Hook release; `v0.8.0` remains the immutable anchor for retired Scout/Bootstrap.
- **Engineering vs. Natural-Use Gate**: Releases qualify on automated invariant tests, Windows/POSIX containment & ACL tests, clean-room sandbox execution, and cross-family blind review; `VERIFIED_NATURAL` remains independently governed by real daily usage.
