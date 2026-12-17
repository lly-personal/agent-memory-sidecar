# Changelog

All notable user-visible changes are recorded here. Starting in `v2.0.0`, this project ships two versioned components (`Core` and `Plugin`); retired `Bootstrap` and `Scout` remain on immutable `v0.8.0`.

## 4.1.3 (2026-12-16)

- **Separate turn-0 task framing from mid-session friction in session digests**: classify turn-0 opening prompts mentioning ablation/overfitting principles under `opening_framing_turns` instead of inflating `overfit_or_defense_warnings` or `incantation_turns`, while keeping mid-session (`turn_idx >= 1`) corrections counted as real friction (`digest.py`, `cli.py`, `tests/test_v4_core.py`).
- Components: Core 4.1.3, Plugin 4.1.3.

## 4.1.2 (2026-12-12)

- **Authoritative Antigravity ACP `conversation_summaries.db` workspace & subagent recall + T3 side-chat unwrapping**: read sibling `conversation_summaries.db` (`workspace_uris`, `parent_conversation_id`, `nesting_depth`) read-only with symlink/reparse guards before scanning transcripts so modern Antigravity ACP/CLI sessions (which move workspace headers out of `USER_INPUT.content`) resolve authoritatively with zero cross-repo bleed and skip non-matching workspaces without disk transcript reads; unwrap nested `<USER_REQUEST>` / `<user_request>`, T3 side-chat preambles, `<assistant_citations>`, and `<USER_SETTINGS_CHANGE>` tags in `_clean_excerpt` (`digest.py`, `docs/specs/interface.md`, `tests/test_v4_core.py`).
- Components: Core 4.1.2, Plugin 4.1.2.

## 4.1.1 (2026-12-11)

- **Legacy bare Codex `AGENTS.md` wrapper stripping**: skip legacy Codex injected `# AGENTS.md instructions\n\n<INSTRUCTIONS>...` blocks (without `for <path>`) in `digest._is_injected_wrapper`, while keeping real user turns starting with `# AGENTS.md instructions\n...` that do not carry `<INSTRUCTIONS>` (`digest.py`, `tests/test_v4_core.py`).
- Components: Core 4.1.1, Plugin 4.1.1.

## 4.1.0 (2026-12-11)

- **Authoritative workspace digest isolation, wrapper/subagent filtering & historical `friction_signals`**: stop inferring Antigravity session workspace ownership from `read_file`/`tool_calls` paths (eliminating cross-repo digest bleed; headerless local logs are reported honestly via `antigravity_workspace_unknown`), skip injected Codex `# AGENTS.md instructions for ...` / `<environment_context>` wrappers and deduplicate mirrored `response_item` + `event_msg` turns, filter delegated subagent / blind-review / `Context handoff` transcripts by default (with `--include-subagents` opt-in), and surface read-only historical `friction_signals` (`overfit_or_defense_warnings`, `incantation_turns`, `multi_skill_tag_turns`, `stall_pings`, `temp_script_cleanups`) directly from scanned sessions (`digest.py`, `cli.py`, `tests/test_v4_core.py`).
- **Bilingual `$lly-memory` trigger & temporary-script triage**: enrich `skills/lly-memory/SKILL.md` `description` with concise Chinese+English natural triggers (`134` chars) and document the three-species temporary compensatory-script triage in `Retro`.
- Components: Core 4.1.0, Plugin 4.1.0.

## 4.0.2 (2026-12-09)

- **True `PYTHONPATH` isolation (`-B -E -S`) & Charter weight / CJK overlap audit**: update `skills/lly-memory/SKILL.md` invocations from `-B -S` to `-B -E -S` so external `PYTHON*` environment variables (including `PYTHONPATH`) are genuinely ignored; surface `charter <N> B · total <M> B` in `agent-memory audit --format human` and use shift-invariant overlapping CJK bigrams in `_token_set` so Charter-vs-rule and rule-pair semantic overlaps are detected accurately (`rules.py`, `cli.py`, `tests/test_v4_core.py`).
- Components: Core 4.0.2, Plugin 4.0.2.

## 4.0.1 (2026-12-07)

- **Windows read-only legacy cache pruning fix**: clear read-only attributes on non-symlink entries in `setup_workstation(..., prune_legacy_cache=True)` so retiring v3 `sources/` directories containing Git `.git/objects/pack/*.idx` files succeeds cleanly on Windows (`setup.py`, `tests/test_v4_core.py`).
- **Four-host skill catalog budget slimming**: trim `skills/lly-memory/SKILL.md` frontmatter `description` from `533 B` to `121 B` to prevent Antigravity `<skills>` context-budget eviction while retaining all four activation intents and zero-overhead silence boundaries.
- Components: Core 4.0.1, Plugin 4.0.1.

## 4.0.0 (2026-12-07)

- **Deep same-UID ablation & core convergence ([ADR 0087](docs/decisions/0087-v4-same-uid-ablation-and-low-friction-convergence.zh.md), superseding [ADR 0086](docs/decisions/0086-v3-four-host-isomorphic-convergence.zh.md))**: consolidate 17 Core modules and release ceremony scripts down to 6 lean stdlib modules (`fs_safe.py`, `rules.py`, `sync.py`, `digest.py`, `setup.py`, `cli.py`) plus slimmed release tooling (`~70%` non-test LOC reduction). Retire Win32 `ctypes` SDDL ACL plumbing, dual directory WALs (`rule_journal.py`), per-path lock pools (`locks/`), proliferating `sources/` sync clones, pre-v3 SQLite migration shims (anchored on immutable `v3.0.0`), duplicate `SKILL.md` Python string copies (`skill.py`), `publish_release.py`, and `verify_release_sandbox.py`, while preserving atomic `fsync` + `os.replace`, `lstat` symlink/reparse rejection, single-file exclusive locking, `os.mkdir()` Windows ACL inheritance, 3-state hash drift guards, `1,024 B` / `8,192 B` rule budgets, Antigravity `<= 24,000 B` two-file splits, `AGENTS.override.md` shadowing checks, and secret redaction.
- **Stable semantic rule slugs, section-scoped drift & low-friction confirmation**: support readable, edit-stable semantic slugs (`^[a-z0-9][a-z0-9_-]{1,63}$`, e.g. `cleanup-refusal`) so wording edits never break Charter cross-references, while maintaining 100% backward compatibility with existing `rule_<12hex>` entries. Scope `rule plan` hashes to the managed block (Charter edits never falsely lock out rule changes), accept direct `--id/--when/--do/--skip/--scope` CLI flags alongside lean/legacy JSON, and allow `--yes` after foreground Diff confirmation (keeping optional `--plan-hash` strict verification).
- **Cross-worktree four-host recall (`digest`) & anti-bloat `audit`**: resolve Git common-dir worktrees across Codex, Pi, Claude Code, and Antigravity; discover enrolled Antigravity T3/CLI brain directories and unwrap `transcript_full.jsonl` `<user_request>` + `PLANNER_RESPONSE.response`; apply workspace-first directory filtering for Pi (keeping active `/tree` walk) and Claude Code; strip `<t3_code_instructions>` and skill-dump boilerplate before secret redaction. Add read-only `agent-memory audit` to surface budget pressure, Antigravity shard headroom, dangling Charter refs, upgradeable legacy hash IDs, oversized rules, and overlap candidates.
- **Single-source `lly-memory` packaging & zero-clone `sync`**: package tracked `skills/lly-memory/` directly via `pyproject.toml`, read global rules via local checkout or zero-clone `git fetch` + `git show` with `--from-local` support, and add `--prune-legacy-cache` in `setup --apply` to clean retired v3 `locks/` and `sources/` directories.
- Components: Core 4.0.0, Plugin 4.0.0; Bootstrap and Scout remain retired on immutable `v0.8.0`; pre-v3 SQLite upgrades bridge through immutable `v3.0.0`.

## 3.0.0 (2026-12-04)

- **First-principles state-machine ablation & four-host isomorphic convergence ([ADR 0086](docs/decisions/0086-v3-four-host-isomorphic-convergence.zh.md), superseding [ADR 0083](docs/decisions/archive/0083-multihost-capability-ladder.zh.md))**: retire 10 SQLite/Hook/`.pyz` modules (`database.py`, `authorization.py`, `runtime_hook.py`, `runtime_ledger.py`, `runtime_package.py`, `runtime_selftest.py`, `installation.py`, `event_policy.py`, `store_lifecycle.py`, `ambient_capability.py`) and per-turn Codex `UserPromptSubmit` / `compact` shell hooks, reducing normal-turn overhead to `0 ms` while retaining the ~3.1k LOC physical-containment, exclusive file-lock (`lock_paths`), capacity-budget (`8,192 B` / `1,024 B`), and Antigravity `<= 24,000 B` two-file split guards.
- **Four-host locked `plan_hash` rule governance & split-brain elimination**: open `agent-memory rule list | plan | apply | revoke` across Codex, Antigravity/T3, Pi, and Claude Code using deterministic `--plan-hash` verification rechecked under `lock_paths()`. Separate `editable_source_root` from remote sync snapshots in `instruction-sync.json` (`global_instruction_sync_v2`) and atomically project global rule writes/revokes across both `editable_source_root/global/AGENTS.md` and all enrolled local host targets in one locked transaction while blocking remote `sync` from overwriting unpublished local changes.
- **Shared `$lly-memory` Skill & workspace-bounded `agent-memory digest`**: ship tracked `skills/lly-memory/` (`SKILL.md` + `agents/openai.yaml`) installed identically into `~/.agents/skills/lly-memory` and `~/.claude/skills/lly-memory` with `os.mkdir()` Windows ACL inheritance, `source.json` receipts, and self-contained `-B -S` `scripts/agent-memory.py` (`{rule,digest,doctor}`). Add read-only, secret-redacted `agent-memory digest --workspace <dir>` across Codex, Pi (active `/tree` branch walk), Claude Code, and Antigravity transcripts to drive six-outcome owner routing alongside native T3 thread MCP tools.
- **Safe multi-host `v2 -> v3` decommission & cross-machine upgrade shims**: `agent-memory setup --apply` blocks on interrupted journals (`pending_transaction_present`) or unpublished confirmed rules (`unpublished_legacy_rule_detected`), migrates legacy per-host `memory.sqlite` `global_instruction_binding` rows (including Antigravity two-file digests) into `instruction-sync.json`, removes only registered Sidecar `runtime-hook` entries from `~/.codex/hooks.json` (preserving unrelated hooks), and retires legacy `agent-memory` skill copies and migrated SQLite files.
- Components: Core 3.0.0, Plugin 3.0.0 (`v2.0.0` remains the final SQLite/Hook anchor; `v0.8.0` remains the Scout/Bootstrap and pre-Core-v1 upgrade anchor).

## 2.0.0 (2026-12-04)

- **Major architecture ablation & single-source convergence ([ADR 0085](docs/decisions/0085-v2-ablation-and-core-convergence.zh.md))**: retire `skills/global-owner-scout/` (~8.7k LOC), `skills/agent-memory-workstation-bootstrap/` (~5.2k LOC), `plugins/agent-memory-sidecar/skills/engineering-contract-review/`, `scripts/deploy_multihost.py`, `src/agent_memory_sidecar/core_cutover.py`, and the duplicate `.agents/skills/agent-memory-bootstrap-anchor/` copy. Retain one single-source thin installer (`plugins/agent-memory-sidecar/skills/agent-memory-bootstrap-anchor/scripts/install.py`, `<=200` LOC stdlib) plus native Codex/Pi/Claude manifests (`v0.8.0` remains the immutable historical rollback and pre-Core-v1 two-hop upgrade anchor).
- **Retire passive ambient discovery & slim Codex Hook to `<=48 B`**: remove `AMBIENT_V4` per-turn discovery prose, `proposal create/replace/confirm/discard` CLI ceremonies, and Scout `rule_revision_bundle_v2` / 32-hex `selection_token` bundles. Codex `UserPromptSubmit` / `compact` hooks now emit only the pure opaque anchor `approval_ref=user_prompt:<event_id>` (`<=48 B`), preserving single-use scope-bound authorization while eliminating per-turn prompt pollution.
- **L1 sync elevation & L3 Unified Diff UX**: promote four-host global sync to top-level `agent-memory sync [--dry-run | --apply]` (retaining `instructions sync` alias and deduplicating Claude/Antigravity exit logic); converge L3 Codex-only commands to `agent-memory rule list | plan | apply | revoke` (keeping `rule preview` / `rule deploy` aliases) with Unified Diff output, `x / 8,192 B` budget bars, explicit `replaced_rules` clauses for edits/consolidations, and `--format human|json`.
- **Zero-migration Store safety & Windows ACL preservation**: keep the Core v1 seven-table SQLite schema unchanged so existing `v0.5–v0.8` Windows/macOS workstations upgrade seamlessly, add read-only dirty-journal preflight (`transactions/` & `instruction-sync-recovery.json`) to `setup` and `doctor`, slim `$CODEX_HOME/skills/agent-memory/SKILL.md` (removing 13 scripted terminal boilerplate lines), and retain `os.mkdir()` Windows `CodexSandboxUsers` inherited ACLs and `-B -S` self-contained execution.
- Components: Core 2.0.0, Plugin 2.0.0 (Bootstrap and Scout retired; ADR 0083 Codex-only L3 gate and Freeze Gate natural-use rows remain intact).

## 0.8.0 (2026-12-03)

- **Scheduled Scout retirement & ADR 0084**: formally retire the long-paused Scheduled Scout surface (`rolling_72h`, `surface=scheduled`, `::inbox-item` wrapper, `PILOT_MODEL=gpt-5.6-sol`, Bootstrap `apply_enrollment` / Enrollment Pack / Host Profile / `validate-prompt`, with `v0.7.7` preserved as historical anchor) while strictly retaining active consumers (`verify_visible_output.py` interactive conservation, `enrollment.py` `inspect-project`/`install-skill`/`tree_hash`, `source_cutover.py` reconcile/rollback engine, `core_cutover.py`, `validate_output_selftest.py`, and `rule_bundle_preview_v1`).
- **Four-host Markdown-first Scout UX repair**: convert conversation brief handoffs from semicolon walls into scannable bullet lists, remove phantom `"可选择总览、路径或矩阵"` copy on `inspect`, group `contains` hierarchies via Mermaid `subgraph` in `project_map.py`, fold verbose edge/claim matrices and `## 技术附录` into `<details>` without weakening `verify_visible_output.py` conservation, and clean leaked English labels in Chinese decision cards.
- **Single-plane `$lly-product-craft` HTML ablation**: ablate optional `assets/project-map.html` from a 7-tab SPA + custom `drawGraph()` SVG polyline router into a quiet single-plane semantic reading sheet with in-place selection continuity, journey-compatibility continuation filtering (`journeyCovers`), arbitrary-depth nested advice reachability, collapsed-group descendant-edge projection (`projectRelations`), real clipboard copy fallback when `window.openai.sendFollowUpMessage` is absent, and verified passes across `tests/scout_project_map_browser.js` (5 fixtures + 3-level nested advice) and 6/6 viewport×scheme `ui-gate.mjs` + visual Craft Gate on a 12-node multi-module payload.
- **Four-host mental model & progressive-disclosure slimming**: refresh `docs/user-guide.zh.md` for all 4 hosts (explicitly warning that Antigravity `/learn` is workspace-local only and must not edit L1-managed `01`/`02` global files), remove redundant version literals from `skills/global-owner-scout/references/contracts.md`, slim `src/agent_memory_sidecar/skill.py`, Scout/Bootstrap/Anchor `SKILL.md`, and `docs/specs/{axioms,topology,interface}.md`, codify the pre-release old-vs-new isolated A/B + counterfactual gate in ADR 0084, and speed up `test_instruction_sync.py` / `test_global_owner_scout_v5.py` without reducing `-B` or CLI UTF-8 smoke coverage.
- Components: Core 0.8.0, Plugin 1.13.0, Bootstrap 2.7.0, and Scout 5.21.0; active Project v7/v8, Review Pack v8/v9, Delivery v2, and Deployment Pack v4 wire contracts and Freeze Gate natural-use rows remain unchanged.

## 0.7.7 (2026-12-01)

- **Release, deploy, and RC workflow hardening**: close post-`v0.7.6` peer-review findings across `scripts/deploy_multihost.py`, `scripts/publish_release.py`, `scripts/sync_release_versions.py`, `scripts/verify_release_sandbox.py`, and `.github/workflows/release-candidate.yml`, including strict sandbox command-execution matching, Pi user-scope pinning, Claude rollback readback, Antigravity state-hash guards, sync unlink rollback, and pinned RC commit resolution (PR #102, #103).
- **Scout audit receipt vs. composed narrative separation**: align `skills/global-owner-scout/SKILL.md` with `docs/specs/interface.md` so Scout's frozen audit receipt stays separate from human-facing narrative presentation when composed with visual or media capabilities (PR #104).
- **CI and build-system dependency alignment**: update pinned GitHub Actions (`actions/setup-python` 7.1.0, `actions/upload-artifact` 7.0.2, `actions/download-artifact` 8.0.2, and synchronized `github/codeql-action/init` + `analyze` 4.39.4) and `setuptools==84.2.1` in `pyproject.toml`.
- Components: Core 0.7.7, Plugin 1.12.7, Bootstrap 2.6.4, and Scout 5.20.4; active Project v7/v8, Review Pack v8/v9, and Delivery v2 wire contracts and Freeze Gate natural-use rows remain unchanged.

## 0.7.6 (2026-11-24)

- **Tiered CI gate, PR concurrency & release-candidate workflow**: add PR-only `concurrency` (`cancel-in-progress` on `pull_request`), converge `portable-global-instructions.yml` to a 5-boundary PR contract matrix (`windows` 3.12/3.13, `macos` 3.13, `ubuntu` 3.11/3.13) + 2 cross-OS wheel smoke jobs + `core-gate` (`if: always()`) + fast `push: main` Ubuntu release smoke (with Ruleset `main-governance` converged from 24 jobs to `core-gate` + CodeQL `analyze`), and move the full 3x3 matrix and on-demand hosted `performance-observation` to `.github/workflows/release-candidate.yml` (`workflow_dispatch`).
- **Pre-tag native sandbox gate, single-source version sync & resilient promotion**: add `scripts/verify_release_sandbox.py` (pre-tag Windows Codex `--sandbox read-only` installed-entry check on isolated `git archive` candidate commits), `scripts/sync_release_versions.py` (single-source version and byte-identical dual Anchor synchronizer), and `publish_release.py download-draft` / `--allow-ancestor-main`; replace hardcoded release version literals in distribution/reconcile/Scout tests with dynamic cross-file consistency checks.
- **Unified four-host deployment orchestrator**: add `scripts/deploy_multihost.py` (`--dry-run` / `--apply`) to resolve one immutable Release once and reconcile Codex (`workstation-reconcile`), Pi (clean checkout check + commit pin), Claude Code (native plugin CLI without manual cache mutation), and Antigravity (atomic physical-containment projection of `global-owner-scout` and `engineering-contract-review` with SHA-256 readback), preserving ADR 0083 L1/L2 boundaries.
- **Surgical repo ablation & role-based doc navigation**: remove duplicate `canonical_json`/`sha256_bytes` in `scout.py`, decouple normal Scout runtime modules (`render_review.py`, `verify_visible_output.py`, `prepare_delivery.py`, `scout.py`) from top-level `validate_output_selftest.py` imports, remove the stale permissive `PUBLIC_EXPORT_RECEIPT` test fallback in `test_global_owner_scout_v5.py` (keeping the release builder rejection guard), narrow Bootstrap `SKILL.md` daily reading scope, archive `docs/operator-reference.zh.md` out of the active `docs/README.md` route, add role-based quick navigation to `README.md`, and record the `v0.7.3` protected unpublished tag & 2026-11-24 CI/release addendum in `COMPATIBILITY.md` and `ADR 0077`.
- Components: Core 0.7.6, Plugin 1.12.6, Bootstrap 2.6.3, and Scout 5.20.3; active Project v7/v8, Review Pack v8/v9, and Delivery v2 wire contracts and Freeze Gate natural-use rows remain unchanged.

## 0.7.5 (2026-11-24)

- Defer `tempfile.gettempdir()` resolution in `InstructionRepository.lock_root` to write-time (`lock_paths()`) instead of `__init__`, fixing `FileNotFoundError: No usable temporary directory found` when running `agent-memory rule list` inside a strictly read-only sandbox (such as Codex Windows `-s read-only`) where no temporary directory is writable (`instructions.py`, `tests/test_cli_and_package.py`).
- Components: Core 0.7.5, Plugin 1.12.5, Bootstrap 2.6.2, and Scout 5.20.2.

## 0.7.4 (2026-11-24)

- Add strict read-only Store connection mode (`CoreDatabase(..., read_only=True)`) using SQLite URI `?mode=ro`, `PRAGMA query_only = ON`, and read-only identity checks (`validate_store_identity` with no `chmod`/`SetFileSecurityW` mutation), rejecting write transactions (`store_read_only`) and translating OS `PermissionError` into structured `store_permission_denied` instead of `internal_error` (`database.py`, `file_security.py`).
- Switch `agent-memory rule list` to open Core Store read-only and, when a restricted sandbox (such as Codex Windows `-s read-only`) cannot access the private Store (`store_permission_denied`), continue reading confirmed rules and capacity directly from authoritative `AGENTS.md` while honestly reporting `pending_count: null`, `state_counts["待确认"]: null`, and `pending_status: "store_access_restricted"` (keeping missing, corrupt, symlinked, or schema-mismatched Stores fail-closed; `cli.py`, `rule_service.py`, `docs/specs/interface.md`).
- Add regression tests covering read-only file/directory Store queries, write-transaction rejection, corrupt DB fail-closed behavior, and `rule list` restricted-Store degradation (`tests/test_core_database.py`, `tests/test_cli_and_package.py`).
- Components: Core 0.7.4, Plugin 1.12.4, Bootstrap 2.6.2, and Scout 5.20.2.

## 0.7.3 (2026-11-24)

- Close security, rollback, and UX findings from post-`v0.7.2` multi-model blind peer review and fresh-session handoff acceptance:
  - **Doctor Hook interpreter boundary**: restrict `_recorded_hook_interpreter()` to entries bound to the active `runtime.artifact_path` + `runtime-hook`, and only execute `[hook_interp, "--version"]` when `hooks.json` matches the Store-bound `hook_config_sha256` (`codex_integration.py`).
  - **Instruction sync rollback & POSIX `dir_fd` hardening**: set `config_written = True` before `atomic_write(config_path, ...)` so post-replace failures still roll back `instruction-sync.json` prior to deleting `snapshot_root`, and use held `home_fd` / `rules_fd` / `stage_fd` / `state_fd` descriptors throughout `unenroll_antigravity` on POSIX (`instruction_sync.py`).
  - **Antigravity Scout write boundary, snapshot order & POSIX transcript pin**: enforce strict zero-exemption validation on `[project_root, SKILL_ROOT]` independently of `app_data_dir` (closing the `app_data_dir == project_root` coincidence bypass), collect full Git snapshots after output authorization and before writing capture files so missing-`HEAD` repos leave no orphan files, and read transcripts via `dir_fd` on POSIX (`antigravity_native.py`).
  - **Scout first-answer evidence provenance, `prepare_delivery` validation & per-object `evolution` tab**: qualify `关键交接` claims with `[evidence_layer · environment]` in `render_conversation_brief()`, validate packs before inspecting `project_map` in `prepare_delivery()` (avoiding `AttributeError` on malformed `{"project_result": null}` inputs while keeping single visual rendering), and scope `evolution` tab visibility in `assets/project-map.html` to the currently selected object (`render_review.py`, `prepare_delivery.py`, `assets/project-map.html`).
  - **Four-host doc alignment & cold-start navigation**: add Antigravity L1/L2 coverage and `--unenroll-antigravity` guidance to `README.md`, add the Antigravity column to `docs/specs/topology.md` and `specs/public-distribution-v1.md`, align `docs/README.md`, mark `docs/codex-desktop-setup.md` as a historical snapshot, add `COMPATIBILITY.md` / `-B` verification guidance to `AGENTS.md`, and include `COMPATIBILITY.md`, `CHANGELOG.md`, and `CONTRIBUTING.md` in `scripts/check_doc_links.py`.
- Components: Core 0.7.3, Plugin 1.12.3, Bootstrap 2.6.2, and Scout 5.20.2; active Project v7/v8, Review Pack v8/v9, and Delivery v2 wire contracts and Freeze Gate natural-use rows remain unchanged.

## 0.7.2 (2026-11-24)

- Fix Antigravity L2 native Scout capture boundary and pre-authorization reads: allow the exact host-granted `<appDataDir>/brain/<session-id>` directory while continuing to reject `<appDataDir>`, `brain`, sibling sessions, `.system_generated`, subdirectories, project roots, and skill roots; validate `app_data_dir` physical directory chains, pin transcript reads, verify index file readback, and move output-root validation ahead of untracked project file hashing (`antigravity_native.py`, `history_import.py`, `scout_security.py`, `scout.py`).
- Fix zero-card Scout Review Pack validation by host generation: preserve strict `owner_parity=None` for Native `Project v8` / `Review Pack v9`, accept either `None` or valid `owner_parity` for Codex `Project v7` / `Review Pack v8` zero-card outcomes (`no_material_delta`, `failed`, `output_budget_exceeded`, zero-card `degraded`), and skip unnecessary `prepare_review` Owner reads in `seal-delivery` when no rule candidates exist.
- Harden Windows deep-path `instructions sync` and rollback safety: enable `-c core.longpaths=true` on Windows Git wrappers with sanitized error reasons, apply Windows extended-path handling at Win32/copy/cleanup boundaries without changing the `sources/<hash>/<commit>` contract, stage snapshots atomically, clear read-only `.git/objects` attributes during rollback cleanup, verify per-object Store/config ownership and clean SQLite `-journal` sidecars on rollback, and harden `unenroll_antigravity` with physical directory holds, re-verified capture identity, and accurate host error messages.
- Improve Scout first-answer clarity, delivery efficiency, and `project-map.html` craft without changing wire contracts or Freeze Gate status: include causal handoff steps and edge facts in `render_conversation_brief()`, deduplicate double `render_visual()` calls in `prepare_delivery()` while keeping frozen Delivery v2 HTML, remove `.at-link:hover` layout jitter, guard `:hover` with `@media (hover: hover)`, add `prefers-reduced-motion` and `tabular-nums`, flatten nested `.at-network` borders with readable SVG edge labels, dynamically scope the discussion CTA to the selected object, and hide empty `evolution` tabs cleanly.
- Add `hook_interpreter_missing` probe to `agent-memory doctor`, retire dead pre-cutover `validate_export_receipt` / `private_engineering` branches from `scripts/build_release_artifacts.py` (requiring tracked `PUBLIC_AUTHORITY.json` and rejecting unexpected legacy `PUBLIC_EXPORT_RECEIPT.json`), replace hardcoded `"5.20.0"` literals in `enrollment.py` with `SCOUT_VERSION`, add `specs/global-instruction-sync-v1.md` to `scripts/check_doc_links.py`, and align `README.md`, `axioms.md`, `topology.md`, `interface.md`, and `operator-reference.zh.md` with four-host ADR 0083 and current release versions.
- Components: Core 0.7.2, Plugin 1.12.2, Bootstrap 2.6.1, and Scout 5.20.1; active Project v7/v8, Review Pack v8/v9, and Delivery v2 wire contracts and Freeze Gate natural-use rows remain unchanged.

## 0.7.1 (2026-11-23)

- Fix Windows Codex sandbox `Access is denied` on installed `$CODEX_HOME/skills/agent-memory`: replace `tempfile.mkdtemp()` staging in `src/agent_memory_sidecar/skill.py` with exclusive `os.mkdir()` so Python 3.12+ preserves inherited parent ACLs (including `CodexSandboxUsers:(I)(OI)(CI)(RX)`) instead of applying a protected owner-only DACL, and add a Windows `icacls` inheritance regression test.
- Align stale `Bootstrap 2.4.2` version references in `docs/specs/topology.md` and `docs/specs/interface.md` to `2.6.0`.
- Components: Core 0.7.1, Plugin 1.12.1, Bootstrap 2.6.0, and Scout 5.20.0.

## 0.7.0 (2026-11-23)

- Isolate Codex-only `agent-memory` Skill installation to `$CODEX_HOME/skills`, exclude `core_cutover.py` and `instruction_sync.py` from its daily Skill bundle (lazy-imported in `cli.py`), replace four-column pipe receipts with concise plain-Chinese outcomes, retire `scripts/build_public_export.py` and `specs/public-export-allowlist-v1.json`, and update Anchor/Bootstrap docs for Antigravity L1.
- Fix Scout cross-host and boundary defects: omit Codex-only `resolve-owner-parity` and `prepare-review` from `preflight-summary` for `pi`/`claude`/`antigravity`, gate Codex PUA `\ue200visualize` tokens to `--host codex --with-visual` (defaulting to lightweight Markdown + standard Mermaid), require an actual `recovery_bundle` for legacy `open_succeeded` confirmation eligibility, and validate `evidence_window` before reading `kind`.
- Redesign Scout presentation and workflow ergonomics: emit standard Mermaid `flowchart LR` maps in Markdown, collapse `### 完整核对依据` and technical receipt/deployment hashes inside `<details>`, add concrete Chinese recovery steps to every Terminal v1 receipt, redesign `assets/project-map.html` with self-contained CSS token fallbacks, left-aligned layout, card-bordered SVG connector routing, and clean single-bar view tabs, add composite `scout.py seal-project` and `seal-delivery` commands, and add the 4-journey Anti-Snowball Freeze Gate to `COMPATIBILITY.md`.
- Components: Core 0.7.0, Plugin 1.12.0, Bootstrap 2.6.0, and Scout 5.20.0; active Project v7/v8, Review Pack v8/v9, and Delivery v2 contracts remain compatible, while natural UX acceptance and later adoption remain separate evidence.

## 0.6.16 (2026-11-21)

- Add Antigravity L1 two-file global instruction projection (`01-global-charter.md` + `02-confirmed-rules.md`) with a hard `<= 24,000` byte gate and exact `--unenroll-antigravity` exit rollback, add `CLAUDE.md` (`@AGENTS.md`) multi-host repository entrypoint, and add the read-only Antigravity L2 native Scout lane (`scripts/antigravity_native.py`) with hardened transcript path-chain and session-scope checks (PR #88–#91).
- Components: Core 0.6.16, Plugin 1.11.12, Bootstrap 2.5.14, and Scout 5.19.11; active Project v7/v8, Review Pack v8/v9, and Delivery v2 contracts remain compatible, while complete natural handoff and adoption remain separate evidence.

## 0.6.15 (2026-11-17)

- Decouple Scout cross-host environment sniffing (`PI_ACP_SESSION`, `T3CODE_*`, `CODEX_THREAD_ID`) from explicit state handles (`--state`), relax backticked code/path token length checks in Chinese user-facing prose while keeping natural-prose English runs constrained, and restore broken-symlink physical scan isolation on Windows.
- Components: Core 0.6.15, Plugin 1.11.11, Bootstrap 2.5.13, and Scout 5.19.10; active Project v7/v8, Review Pack v8/v9, and Delivery v2 contracts remain compatible, while complete natural handoff and adoption remain separate evidence.

## 0.6.14 (2026-11-16)

- Retire the legacy Scout v4 compatibility adapters (`render_review_v4.py`, `validate_output_v4.py`, `QDR-0001`), consolidate physical file and path security primitives across Core, Bootstrap, and Scout, and decompose large Core, Bootstrap, and Scout modules while preserving existing facade imports.
- Add `scout.py preflight-summary --host ... --purpose ...` for zero-read deterministic orientation, slim Scout guidance documents, and record ADR 0083 defining the Codex, Pi, and Claude Code multi-host capability ladder and L3 confirmation gate.
- Components: Core 0.6.14, Plugin 1.11.10, Bootstrap 2.5.12, and Scout 5.19.9; existing active Project v7/v8, Review Pack v8/v9, and Delivery v2 wire contracts remain compatible, while complete natural handoff and adoption remain separate evidence.

## 0.6.13 (2026-11-15)

- Receive native JSON through a Windows terminal as soon as CR or LF arrives, without waiting for EOF or clipping long Unicode input.
- Make the existing Card and Review Pack hash commands discoverable through `describe-input`, and explain their order before preparation and delivery.
- Components: Core 0.6.13, Plugin 1.11.9, Bootstrap 2.5.11 and Scout 5.19.8; existing result formats and semantic validation remain unchanged, and complete natural handoff remains unverified.

## 0.6.12 (2026-11-15)

- Recover successful clipped native fields by increasing the permitted per-item allowance on the same source/cursor; handle actual rejected requests by their schema/error instead of treating both as one capacity failure. Preserve unfinished work and unknown stopping causes.
- Give the existing source-first reviewer the complete map as well as cards. Check dependency direction, source-derived operational paths and actual intervention actors; recovery and hashes do not prove those semantics.
- Add a neutral correction/index/query semantic sample and a legitimate control without release or installation stages. No new controller, schema, state, runtime algorithm, permission or model change; full natural handoff remains unverified.
- Components: Core 0.6.12, Plugin 1.11.8, Bootstrap 2.5.10 and Scout 5.19.7.

## 0.6.11 (2026-11-14)

- Put the existing Skill/cache baseline before the first helper; retain a missed past window without inventing privacy failures, resetting history or granting automatic acceptance.
- Reuse the existing canonical project identity inspector; preserve valid historical artifacts and revoke only a noncanonical identity claim. Add the real failures to existing source/rubric obligations.
- Components: Core 0.6.11, Plugin 1.11.7, Bootstrap 2.5.9 and Scout 5.19.6. No new validation gate, schema, configuration or model change; complete natural handoff remains unverified.

## 0.6.10 (2026-11-14)

- Recover selected reports from the original structured manifest; retain old receipts as locator-only input. Human prose and Markdown no longer gate artifact handoff or attest display/approval; preserve file identity, source/object bindings and actual Core authorization.
- Separate cache differences, attributed helper writes and execution identity; `-B` suppresses automatic bytecode generation but can read cached code. Preserve unknowns and the original evidence without clearing caches.
- Components: Core 0.6.10, Plugin 1.11.6, Bootstrap 2.5.8 and Scout 5.19.5. Existing formats remain readable; original failures, assisted recovery and later verification retain their distinct scope. Complete natural handoff remains unverified.

## 0.6.9 (2026-11-14)

- Preserve complete native return objects before summary output through the Scout CLI, including indexes and errors, while keeping history-source validation separate.
- Transfer the object through framed standard input without waiting for terminal EOF or putting data in shell commands; restore owned-terminal modes after normal exit, Ctrl-C and catchable POSIX SIGTERM.
- Explain an incomplete review without incorrectly asserting that native calls did not return, and retain premature-stop and assisted-recovery counterexamples without relaxing coverage or receipt rules.
- Components: Core 0.6.9, Plugin 1.11.5, Bootstrap 2.5.7 and Scout 5.19.4; complete natural review and later adoption remain unverified.

## 0.6.8 (2026-11-14)

- Distinguish successful but unrecoverably clipped native content from native-call errors through the existing bounded coverage contract; preserve recoverable failures and continue within the original authorization.
- Describe an unavailable output directory without inferring that the user withheld authorization or making optional preview a prerequisite.
- Add a byte-preserving native-final transfer example that rejects native truncation before writing; receipt verification does not establish missing surrounding prose. Retain the compatibility adapter's original deletion conditions.
- Components: Core 0.6.8, Plugin 1.11.4, Bootstrap 2.5.6 and Scout 5.19.3. Existing result and delivery formats remain readable; natural recovery and complete fresh-session adoption remain separate evidence.

## 0.6.7 (2026-11-13)

- Keep recorded journeys, prerequisites, constraints, recovery and source status when continuing from a selected map object.
- Use the existing Scout entry to explain project roles and scenarios without requiring users to combine methods; keep unknowns, conflicting evidence and read-only boundaries visible.
- Components: Core 0.6.7, Plugin 1.11.3, Bootstrap 2.5.5 and Scout 5.19.2. Existing result and delivery formats remain readable; natural adoption is separate evidence.

## 0.6.6 (2026-11-13)

- Check Engineering Contract Review alongside Bootstrap and Scout during native project consumer verification, including duplicate or changed entries.
- Preserve explicitly disabled Plugin entries and independent local copies; an intentionally disabled review skill remains visible in the result.
- Components: Core 0.6.6, Plugin 1.11.2, Bootstrap 2.5.4 and Scout 5.19.1. Installation and natural adoption remain separate.

## 0.6.5 (2026-11-13)

- Preserve independent responsibilities and their exceptions when reviewing compound contracts, and check hot-path work and state against actual needs.
- Use the plugin-qualified name in the Codex skill's suggested prompt. Independently maintained skill copies remain untouched.
- Components: Core 0.6.5, Plugin 1.11.2, Bootstrap 2.5.3 and Scout 5.19.1. Installation and natural adoption remain separate.

## 0.6.4 (2026-11-12)

- Route Pi and Claude Scout preparation to the existing native result descriptors, and locate sibling methods through native discovery or declared plugin paths.
- Add read-only parameter help for Claude capture and prefer native file readers for long references so agents can discover the existing flow without reading helper implementations.
- Preserve complete review obligations and unknown history coverage; full natural review and any reduction in time or token use remain unverified.
- Components: Core 0.6.4, Plugin 1.11.1, Bootstrap 2.5.3 and Scout 5.19.1. Bootstrap only synchronizes managed component identities.

## 0.6.3 (2026-11-12)

- Add Claude's ordinary namespaced Scout entry using the same method source as Codex/Pi; project only native discovery paths in portable artifacts.
- Keep native startup-project substitutions distinct from inherited execution cwd and historical sources. Reject tree mismatches before history, preserve current permissions and handle shell arguments as literal data.
- Prepare the pinned official history SDK separately under native plugin data, without another Claude CLI or on-demand installation. Preserve partial runtime failures and seal scoped pages through the existing importer.
- Native discovery and scoped SDK capture do not prove natural model routing, a complete semantic review or full history. No new model trial or business-project change is included.
- Components: Core 0.6.3, Plugin 1.11.0, Bootstrap 2.5.2 and Scout 5.19.0. Bootstrap only synchronizes managed component identities.

## 0.6.2 (2026-11-11)

- Expose the shared Scout source and a read-only context/capture tool through Pi's native package. Bind the current session to its Git root and seal SDK snapshots through the existing immutable importer without model transcription.
- Add bounded Project v8 / Review Pack v9 consumers for Pi/Claude native sources. Preserve unknown coverage, engineering-only advice and historical Codex result semantics; do not claim complete history or natural adoption.
- Accept an exact output root explicitly selected in the current native request while retaining all containment and immutable-write guards. Reject project-local executable shadowing and stale turn-success observations.
- Document when and where to invoke Pi Scout, what the agent handles and which paths remain unverified. Claude's ordinary Scout projection is not included; its scoped SDK/init adapters remain separate from that entry.
- Components: Core 0.6.2, Plugin 1.10.0, Bootstrap 2.5.1 and Scout 5.18.0. Bootstrap only updates managed component identities; existing Core rule, approval and storage contracts are unchanged.

## 0.6.1 (2026-11-11)

- Expose the existing Engineering Contract Review source through the native Pi package and Claude Code plugin, alongside its Codex plugin entry; keep one method source and the existing Plugin version owner.
- Include and validate all three discovery manifests in the portable release. Installation, model invocation and later adoption remain separate evidence.
- Document the native session interfaces available to Scout on Pi and Claude Code, and the unqualified binding, history coverage and output-grant boundaries; do not install the Desktop-bound Scout through these method packages.
- Components: Core 0.6.1 and Plugin 1.9.0; Bootstrap 2.5.0, Scout 5.17.0 and existing review contracts are unchanged.

## 0.6.0 (2026-11-11)

- Explicitly enroll Claude Code in the existing canonical instruction sync, projecting the same published document into its user-level CLAUDE.md while preserving Codex/Pi behavior.
- Preview and apply a scoped Claude exit before returning to an older Codex/Pi-only sync runtime, preserving user edits and other host state.
- Keep file delivery, native instruction and skill discovery, actual model execution, and user adoption as separate evidence; Claude Hooks and Desktop-bound Scout remain outside this sync capability.
- Components: Core 0.6.0, Plugin 1.8.0 and Bootstrap 2.5.0; Scout 5.17.0 and existing review contracts are unchanged.

## 0.5.16 (2026-11-10)

- Freeze native history pages through the Scout import-history helper instead of model-written JSON chunks; preserve identity, cursors and truncation metadata with immutable readback.
- Accept file inputs for existing result helpers and describe current shared validator fields; preserve Project v7, Review Pack v8 and Delivery v2.
- Keep source acquisition separate from semantic analysis, and installed/component checks separate from natural-use acceptance.
- Components: Core 0.5.16, Plugin 1.7.16, Bootstrap 2.4.9 and Scout 5.17.0. Bootstrap only updates component identities.

## 0.5.15 (2026-11-09)

- Explain how ordinary tasks reach the current Owner, formal tool, required dependencies and actual result consumer; distinguish each observed failure layer.
- Consume optional workflow-evaluation evidence without launching batches, writing project cases, or expanding a read-only Scout request into target-project acceptance.
- Align the active glossary with current-task Local/worktree execution and Delivery v2; remove obsolete extra-controller implications.
- Check discoverable Skill entries rather than historical cache-only directories. Preserve unrelated local state and separate structural tests from real-host adoption.
- Components: Core 0.5.15, Plugin 1.7.15, Bootstrap 2.4.8 and Scout 5.16.0; Project v7, Review Pack v8 and Delivery v2 remain compatible.

## 0.5.14 (2026-11-04)

- Explain project goals and real action consequences before recommendations; preserve descendant relationships, shared ownership and the visible journey during discussion.
- Use native presentation controls and theme. Choose expression by project and question: retain the overview as one reusable option, accept another evidence-bound native composition, or deliver text without forcing an interactive view.
- Recover selected projects, nodes, relationships, journeys and advice from the verified original report. Validate complete actual replies rather than links to separately saved receipts; retain immutable historical evidence.
- Regress the real failed journey alongside cross-project, partial-knowledge, native-layout and alternative-presentation cases. Technical qualification does not establish natural adoption or user comprehension.
- Components: Core 0.5.14, Plugin 1.7.14, Bootstrap 2.4.7 and Scout 5.15.0; Project v7, Review Pack v8 and Delivery v2 remain compatible.

## 0.5.13 (2026-11-04)

- Reconstruct whole-system responsibilities, typed relationships and decision evolution, then explore structure, paths, evidence and layered recommendations using the accepted visual design.
- Separate engineering hypotheses and multi-level refactoring advice from rule candidates. Keep evidence, alternatives, benefit assumptions, migration cost and validation conditions without inventing an accepted change or running unrelated rule preflight.
- Preserve same-report navigation and discussion identities; ignore identical widget-state echoes and prevent programmatic focus scrolling. These local fixes do not prove the Desktop parent conversation's scroll behavior.
- Retain legacy reports read-only, existing rule authorization and cross-project semantics. Add regression and ablation cases for child-advice discovery, complete counterevidence, relation environments and unaffected reading with partial knowledge.
- Components: Core 0.5.13, Plugin 1.7.13, Bootstrap 2.4.6 and Scout 5.14.0; Project v7, Review Pack v8 and Delivery v2.

## 0.5.12 (2026-11-03)

- Recover the exact Scout receipt from real delivery replies that also contain closeout prose or host annotations; keep content, selection and visual bindings strict, and reject ambiguous receipts.
- Resolve native project context without requiring optional project membership metadata: a unique same-host task directory and Git project match is sufficient, while conflicting identities remain blocked.
- Preserve the accepted visual template and generic project topology. Add real failure shapes to existing recovery regression and discovery evaluation; distinguish engineering replay from natural use.
- Components: Core 0.5.12, Plugin 1.7.12, Bootstrap 2.4.5 and Scout 5.13.1; Project v6, Review Pack v7 and Delivery v2 are unchanged.

## 0.5.11 (2026-11-03)

- Integrate the accepted overview and focused-path design with frozen project evidence, contextual matrices and same-chat continuation; derive topology from each target project instead of hardcoding Sidecar workflows.
- Preserve recommendation costs, before/after, exceptions, ownership and current review disposition in the map; covered items do not create work and clarification is not presented as approval.

- Separate current-project viewing from deep review, reconstructing real entrypoints, handoffs, environments, recovery and maintenance responsibilities.
- Deliver an evidence-bound overview, journey and matrix in the current conversation using native controls, source disclosure and explicit follow-up. Browsing never authorizes a write.
- Bind Markdown and interactive content to one frozen result; retain legacy report recovery and readable evidence when interaction is unavailable.
- Components: Core 0.5.11, Plugin 1.7.11, Bootstrap 2.4.4 and Scout 5.13.0; Project v6, Review Pack v7 and Delivery v2.

## 0.5.10 (2026-11-03)

- Align active Scout guidance with conversational delivery: verified advice remains usable without opening the report or after a failed preview, and factual discussion of other modes is allowed.
- Clarify that fresh reviews require explicit invocation while existing reports support natural follow-up; preserve integrity and authorization checks.
- Components: Core 0.5.10, Plugin 1.7.10, Bootstrap 2.4.3 and Scout 5.12.1; runtime behavior and report schemas are unchanged.

## 0.5.9 (2026-11-03)

- Show a brief review overview and the first concrete recommendation in the current chat; keep complete evidence available by link and open it only on request.
- Continue discussing the original report across intervening replies, preserving project and method improvements even when global rules already cover the lesson.
- Keep clarification, failed reviews and preview failures distinct, and verify advice against the same immutable evidence without granting new write authority.
- Components: Core 0.5.9, Plugin 1.7.9, Bootstrap 2.4.2 and Scout 5.12.0; historical opened and queued receipts remain readable.

## 0.5.8 (2026-11-02)

- Keep Bootstrap instructions consistent with Deployment Pack v4 by removing stale duplicate version claims; native entry verification and installation behavior are unchanged.
- Components: Core 0.5.8, Plugin 1.7.8, Bootstrap 2.4.1 and Scout 5.11.1.

## 0.5.7 (2026-11-02)

- Move Bootstrap and Scout development sources out of automatic project discovery; preserve the existing portable layout for installed Anchor upgrades.
- Verify effective Skill entries through native discovery and enablement. Disabled copies no longer cause false drift; duplicate enabled entries and missing capabilities cannot qualify as ready.
- Components: Core 0.5.7, Plugin 1.7.7, Bootstrap 2.4.0 and Scout 5.11.1. Deployment Pack v4 separates native scope/enablement from installation and actual adoption.

## 0.5.6 (2026-11-02)

- Continue requested consumer checks in the original chat after deployment, without requiring another refresh, chat, or repeated request.
- Keep automatic loading, natural adoption, and actual experience explicitly unverified even when installation and project-scope checks pass; remote-host checks cannot use another machine's evidence.
- Components: Core 0.5.6, Plugin 1.7.6, Bootstrap 2.3.3 and Scout 5.11.0; deployment identities, read-only checks and mutation guards are unchanged.

## 0.5.5 (2026-11-02)

- Complete read-only Scout reviews in the invoking task; remove mandatory child-chat/worktree projection and bind helper checks to the explicit consumer project.
- Enumerate native active and archived histories through their cursors, preserving window/EOF coverage and recoverable page failures instead of treating a 50-item page as a total census.
- Recover queued delivery from its original immutable artifact and actual receipt; preserve unobserved display status and require exact human selection plus Fresh Core checks before any rule change.
- Put necessary decisions before reference evidence, remove mandatory actions for already-covered items, and add semantic calibration for composed existing rules and partial coverage.
- Correct current knowledge/release indexes. Components: Core 0.5.5, Plugin 1.7.5, Bootstrap 2.3.2, Scout 5.11.0. Real display, comprehension, natural adoption and cross-device experience are not inferred from these technical checks.

## 0.5.4 (2026-11-02)

- Use the installed Skill description as the single runtime admission owner; remove narrower duplicate trigger lists from Ambient and the Skill body.
- Include existing-rule operations and proposal replies in discovery, distinguish future preferences from one-off output instructions, and preserve one-confirmation and scoped revoke behavior.
- Exercise the installed Hook-to-CLI proposal, confirmation and revocation chain in the existing package regression, including pending state and single-use approvals. Isolated model runs do not qualify Desktop input or passive discovery.
- Components: Core 0.5.4, Plugin 1.7.4, Bootstrap 2.3.1 and Scout 5.10.0; authorization and storage contracts are unchanged.

## 0.5.3 (2026-11-02)

- Memory guidance checks the available Python version and reads current rule authority before claiming that a preference is already covered.
- Missing user events and failed memory commands must not be replaced by direct instruction edits or optional memory notes; receipts must reflect any actual writes.
- A controlled Desktop run verified one explicit authorization and later-task adoption. Passive confirmation and normal-entry revocation remain unverified; installation is not complete experience acceptance.
- Components: Core 0.5.3, Plugin 1.7.3, Bootstrap 2.3.1 and Scout 5.10.0; authorization and storage contracts are unchanged.

## 0.5.2 (2026-11-02)

- Workstation updates no longer fail their runtime self-test when normal event retention removes expired records or another task records an event.
- Successful and failed self-tests remove only their own probe records and preserve unrelated runtime activity.
- Components: Core 0.5.2, Plugin 1.7.2, Bootstrap 2.3.1 and Scout 5.10.0; installed daily operations and authorization contracts are unchanged.

## 0.5.1 (2026-11-02)

- Desktop memory operations now use the command installed with the Skill, without requiring a global CLI or source checkout.
- Doctor checks that installed command from the current project, so a missing or unusable entry cannot be reported ready.
- Deployment receipts render Chinese correctly on Windows and distinguish installed entry conditions from an actual Scout run.
- Components: Core 0.5.1, Plugin 1.7.1, Bootstrap 2.3.1 and Scout 5.10.0; later-task behavior adoption remains separately verified.

## 0.5.0 (2026-10-19)

- Synchronize the published global instruction document to enrolled Codex and Pi hosts with one preview/apply operation and reuse saved bindings on later runs.
- Local edits, overrides and stale previews block overwrites; a failed multi-host update restores affected files and bindings.
- Pi can discover the same release-bound Bootstrap Anchor through its native Git-package entry, and Codex workstation updates preserve the synchronized Owner snapshot.
- Components: Core 0.5.0, Plugin 1.7.0, Bootstrap 2.3.0 and Scout 5.10.0; refresh Codex or start a new Pi session after deployment, with behavior adoption verified separately.

## 0.4.0 (2026-10-16)

- Scalar `rule preview` and the immutable runtime's `preview` now preflight exact proposals and replacements without writes.
- Scalar and bundle planning report every rule and the complete managed block together, including simultaneous overflows. Bundle
  preview v2 adds capacity measurements; Scout accepts v1/v2 and rejects inconsistent v2 readiness.
- Scout now distinguishes rule and block capacity failures, so a rule that exceeds 1 KiB is no longer described as exceeding 8 KiB.
- The generated execution Skill completes authorized formal Owner routing with obligation/exception preservation and read-back,
  distinguishes content delivery from mandatory entry deployment and later adoption, and forbids optional-memory fallback.
- Global preflight checks the effective host target after canonical/local parity, matching deployment's override context.
- The 1 KiB rule and 8 KiB managed-block limits remain revisitable editing budgets; this change does not claim an optimal size,
  a host document limit, or observed model adoption. The v2-producing Core and compatible Scout must ship together.
- Components: Core 0.4.0, Plugin 1.6.0, Bootstrap 2.2.5 and Scout 5.10.0; upgrade Core and Scout together for bundle preview v2.

## 0.3.16 (2026-09-08)

- The Plugin now owns the optional Engineering Contract Review Skill source, references and update path. Its methods are loaded
  only for relevant tasks; maintenance follows the existing Skill handoff and Plugin distribution workflow.
- Method consolidation removes assumptions about a pre-existing Global rule set and makes ordinary task execution independent
  of other installed review Skills. This is not a claim of cross-project benefit or natural model adoption.
- Exact Review Pack selections accept literal `@` or uniformly Markdown-escaped `\@` separators. Extra prose, mismatched selections,
  mixed/double escaping and changed content remain rejected; authorization is still scoped, current and consumed once.
- Installation delivery ends after verified materialization. Anchor, Bootstrap, SOP and the rendered receipt leave consumer
  verification to a later user-initiated request instead of requiring another task or repeated deployment.
- Components: Core 0.3.16, Plugin 1.6.0, Bootstrap 2.2.4 and Scout 5.9.2; existing wire contracts remain unchanged.

## 0.3.15 (2026-09-08)

- Scout and the execution Skill now distinguish approval to develop the mechanism from approval to update the user's Global Owner.
- Technical validation uses isolated Owner and Store fixtures, while real experience and adoption remain for later user-initiated
  use or explicitly requested acceptance runs.
- Core 0.3.15 ships with Scout 5.9.1 and Bootstrap 2.2.3; rule confirmation and atomic write protections are unchanged.

## 0.3.14 (2026-09-08)

- The CLI and immutable Core preview read their JSON input as UTF-8. Chinese Scout rule bundles now preserve their exact content and
  selection bindings on Windows without depending on Python UTF-8 mode or the host locale.
- The public CLI and immutable-runtime regression sends literal Chinese input with Python UTF-8 mode disabled and verifies
  exact full/subset previews without Store creation or target writes. Plugin, Bootstrap, Scout, and contracts remain unchanged.

## 0.3.13 (2026-09-08)

- Scout preserves source candidates while deriving confirmation from the actual Global Owner comparison and installed Core planner.
  Single selections and the complete proposed set receive separate byte-exact previews; an infeasible aggregate no longer offers
  confirmation. Valid combinations that require consolidation remain available without claiming each member works independently.
- Core adds zero-write `rule preview-bundle` and the matching immutable-runtime operation, sharing the actual deployment planner.
- Independent discovery reviewers freeze an original-source obligation inventory before seeing a draft, then compare omissions.
  This order supports evaluation; it does not itself prove semantic recall or user acceptance.
- Corrective review separates compound source actions and their exceptions, and preserves source obligations when a new revision
  consolidates candidates or narrows them against the actual Owner.
  Reusable procedures receive an explicit method entry and applicability check; cross-project reuse alone does not qualify them
  as always-on rules, and an unverified method route remains an open delivery gap.
- Cards display the exact rule near the decision summary and replace identical repeated text with named references. Compact delivery
  receipts reconstruct integrity fields from the bound artifact; queued delivery clearly disables the file's confirmation commands.
- Final receipt verification tolerates only the host's zero, one, or two terminal newlines while preserving all other content checks.
- Components: Core 0.3.13, Plugin 1.5.4, Bootstrap 2.2.2, Scout 5.9.0, Review Pack v6; Project v5 and Delivery v1 remain.

## 0.3.12 (2026-09-07)

### Fixed

- Recovery rechecks commit evidence under target locks and keeps cleanup within
  those locks. New journals bind their source event; committed markers survive
  runtime retention, while unprovable legacy/expired recovery preserves the
  existing targets and journal. Authorized mutations recover before planning;
  partial cleanup remains retryable after a settled journal is atomically retired.
- Approval consumption atomically rechecks the current prompt and its scope/
  expiry, including a prompt replaced after initial validation.

- Authorization consumption uses resolved prompt-event identity, including historical reference hashes and the final atomic
  consumption check. Alternate reference spellings cannot reuse one event across rule operations or proposal discard.
- `rule list` no longer recovers file transactions. Post-commit cleanup failures report the committed mutation and consumed
  approval explicitly, preserving the actual rule state and requiring honest cleanup reporting.
- Interactive Scout checks its declared output root before deep reads and rechecks it at delivery. No-delta output is limited to declared
  covered scope rather than claiming exhaustive project knowledge.

### Added

- Project/Review Pack v5 with six source categories, traceable event and observation dispositions, exact Owner exclusions,
  local-versus-portable behavior judgments, and evidence/card conservation. Empty discovery cannot prove no material delta.
  Discovery indexes current Owner clauses and checks omissions from source material before freezing suggestions.
- A de-identified source exercise with a separately held semantic rubric for learning discovery, exact coverage, legitimate
  project-only exclusions, and result-preserving delivery. Structural tests do not claim semantic recall or later-task adoption.

### Changed

- Scout review pages show a Chinese result, proposed scope, before/after summary, and available choices before technical evidence;
  suggestions remain explicitly inactive until confirmed and successfully written.
- Components: Core 0.3.12, Plugin 1.5.3, Bootstrap 2.2.1, Scout 5.8.0, Review Pack v5. Old v4 payloads must be rebuilt
  from source evidence; there is no synthetic evidence migration. Publication, host deployment, and production adoption are separate.

## 0.3.11 (2026-09-01)

### Fixed

- Workstation reconciliation no longer treats exact Marketplace/Plugin/managed-source/user-level Skill state as proof that every
  Skill visible in Codex Desktop is current. Refreshed consumer verification now consumes the current Desktop project inventory and
  read-only checks project-level same-name Bootstrap/Scout versions and physical hashes.
- A stale or locally divergent project Skill now revokes only the affected completion layer as `consumer_scope_drift`; incomplete
  inventory, unreadable projects, or unsafe Skill trees return `consumer_scope_bounded`. Neither path pulls, resets, deletes, or
  overwrites a project checkout, and output does not retain absolute paths or project IDs.

### Added

- `agent_memory_workstation_deployment_pack_v3` with an explicit `consumer_scope` evidence layer and deterministic Chinese rendering.
- ADR 0080 and a regression matrix for old versions, same-version byte drift, empty/exact scopes, bounded inventory, unsafe aliases,
  path privacy, and `ready` revocation.

### Changed

- The component set is Core 0.3.11, Plugin 1.5.2, Workstation Bootstrap 2.2.0, and Scout 5.7.0. Review Pack remains v4;
  Scheduled Scout remains production-blocked.

## 0.3.10 (2026-09-01)

### Fixed

- Global Owner Scout no longer makes users create a worktree before invoking the project review. The current bound project task is
  now the single front door: a front-loaded preflight step runs before any deep read, Local tasks automatically project the same
  invocation into a host-managed worktree executor, already-isolated tasks continue in place, and the front door reports only the
  native routed-task surface rather than mislabeling task creation as review completion.
- Explicit native thread-page terminal failures now produce honest degraded Session coverage while retaining cards independently
  supported by project Owners, ADRs, Git, tests, or acceptance. Unresumed cells and invalid execution sequences remain hard protocol
  failures and cannot be disguised as degraded coverage.
- Failures before a Delivery manifest exists now use deterministic `global_owner_scout_terminal_v1` receipts. Missing output roots,
  preflight blockers, and render/contract failures no longer call a manifest-only receipt helper or rely on hand-written recovery.

### Added

- A single active `scripts/scout.py` dispatcher for Scout validation, Owner parity, rendering, visible verification, delivery,
  terminal receipts, and controller verification.
- A five-scenario real-entry acceptance matrix covering Local clean, Local dirty, already-worktree, thread-page terminal failure,
  and missing-output-root behavior.

### Changed

- The component set is Core 0.3.10, Plugin 1.5.1, Workstation Bootstrap 2.1.0, and Scout 5.7.0. Review Pack remains v4;
  Scheduled Scout remains production-blocked.

## 0.3.9 (2026-08-22)

### Fixed

- Workstation reconciliation now recognizes the clean Marketplace checkout produced by current Codex CLI versions even when the
  legacy `.codex-marketplace-install.json` is absent. Existing metadata remains strictly validated, while the tracked Marketplace
  manifest supplies the ref for metadata-free snapshots, preventing a successful install from being misreported as unavailable.
- Distribution rollback now observes the same current-CLI checkout shape as the forward path, so a later host-materialization failure
  can restore the previous Marketplace instead of stopping on a false identity conflict.

### Changed

- The component set is Core 0.3.9, Plugin 1.5.1, Workstation Bootstrap 2.0.1, and Scout 5.6.0. Review Pack remains v4;
  Scheduled Scout remains production-blocked.

## 0.3.8 (2026-08-21)

### Fixed

- Workstation deployment no longer accepts a hand-built completion pack while Marketplace or Plugin remains on an older ref,
  version, content hash, or enabled state. Desired Release identity and actual Codex/physical readback now determine the result.
- Desired bundle construction now rebinds the Resolver receipt, Release/archive bytes, public tag/commit, and embedded Plugin/Skill
  versions before any plan or mutation can proceed.
- Dry-run and new-task verification now re-observe live Core runtime, Owner parity, Doctor, Bootstrap, and Scout state; an old green
  cutover receipt cannot hide current host drift or produce a false `noop`/`ready`.
- Plugin/Marketplace repair now participates in the existing source-cutover compensation transaction, so Core, Skill, Doctor, or
  final-readback failure cannot leave a silently claimed mixed-version deployment.
- Source-cutover now treats atomic receipt replacement as the commit point, preventing a post-commit cleanup exception from deleting
  committed sources after an earlier rollback copy was already discarded.
- Published Anchor 1.x `source-cutover` invocations against a complete Resolver output now route through Reconcile v2, avoiding an
  intermediate new-Core/old-Plugin state and a second user-driven deployment cycle.

### Added

- `agent_memory_workstation_reconcile_plan_v2` and `agent_memory_workstation_deployment_pack_v2`, including an explicit
  `reload_required -> new-task consumer verification -> ready` boundary.
- An active Chinese workstation reconcile SOP covering fresh install, same-source update, identity replacement, disabled Plugin,
  rollback, Desktop refresh, and real-second-device evidence.

### Changed

- The component set is Core 0.3.8, Plugin 1.5.0, Workstation Bootstrap 2.0.0, and Scout 5.6.0. Review Pack remains v4;
  Scheduled Scout remains production-blocked.

## 0.3.7 (2026-08-21)

### Fixed

- Release publication no longer depends on an unbound prose-only operator sequence. A deterministic inspect/apply gate binds the
  commit, tag, Changelog, immutable-release policy, and complete local/remote asset digests before publication, then requires
  Release and per-asset attestation verification plus immutable readback.
- Protected release tags are now treated as write-once from their first remote push. A blocker found after tag creation withdraws
  any stale draft and advances to a new semantic version instead of changing repository security policy or attempting to retag.

### Added

- `agent_memory_release_promotion_plan_v1` and `agent_memory_release_promotion_receipt_v1` for the separately authorized
  `verified draft -> attested immutable Release` transition.

### Changed

- The component set is Core 0.3.7, Plugin 1.4.0, Workstation Bootstrap 1.9.0, and Scout 5.6.0. Review Pack remains v4;
  Scheduled Scout remains production-blocked.

## 0.3.6 (2026-08-21)

### Fixed

- Global Owner Scout no longer treats a pre-delivery Markdown verifier as proof of the actual user-visible final. Interactive
  delivery now fails closed unless the complete Review Pack is created outside the reviewed project as an immutable current-task
  artifact and the real task surface is externally read back and verified.
- A real background-worktree canary showed that the Desktop host may return `queued` for a valid task artifact. Scout now preserves
  the content-bound artifact link as externally verifiable `surface_pending`, while keeping confirmation disabled and Production
  qualification blocked until an explicit opened surface is observed.
- A foreground canary showed that a worktree-local Scout 5.6 source does not override the formally installed Scout 5.5 consumer.
  Canary qualification now requires the actual installed Skill version/content identity; legacy inline results are ineligible and
  cannot be counted as Delivery v1 evidence.

### Added

- `global_owner_scout_delivery_v1`, task-artifact creation/readback, compact delivery receipts, and controller-side verification for
  realistic 0/1/3/6/7/8/24-card Review Packs.

### Changed

- The component set is Core 0.3.6, Plugin 1.4.0, Workstation Bootstrap 1.9.0, and Scout 5.6.0. Review Pack remains v4;
  Scheduled Scout remains production-blocked.

## 0.3.5 (2026-08-14)

### Changed

- The public Plugin now verifies and safely materializes the portable release, then runs the formal Workstation Bootstrap in the
  same deployment task. One Codex refresh/new task remains only for automatic Skill discovery, not for deferred host setup.
- Workstation Bootstrap now uses one fresh-plan reconcile path for fresh, update, and legacy hosts. A public manifest preserves an
  existing private Owner only when its clean managed checkout exactly matches Core's bound root and commit; ambiguous state fails
  closed and Owner removal remains a separate decision.
- Release versions are Core 0.3.5, Plugin 1.3.0, Workstation Bootstrap 1.8.0, and Scout 5.5.0.

## 0.3.3 (2026-08-14)

### Fixed

- Source Authority Cutover now consumes Core setup through the real `agent_memory_result_v1.data` boundary. This prevents a successful
  Core setup from being falsely reported as `core_setup_doctor_missing` and leaving source rollback behind an already-updated runtime.
- The materialization regression test now uses the real CLI result envelope and rejects the former mock-only raw result shape.

### Changed

- Core is 0.3.3 and Workstation Bootstrap is 1.7.1; Plugin remains 1.2.1 and Scout remains 5.5.0.

## 0.3.2 (2026-08-14)

### Fixed

- Release Resolver metadata requests now use an explicit `GITHUB_TOKEN`/`GH_TOKEN` or existing non-interactive `gh` authentication
  when available, so an exhausted anonymous GitHub API quota does not block an otherwise valid public cold start.
- GitHub API rate limiting, invalid authentication, and missing release metadata now remain distinguishable fail-closed errors instead
  of collapsing into a generic availability failure.

### Changed

- Core is 0.3.2 and Plugin is 1.2.1; Bootstrap remains 1.7.0 and Scout remains 5.5.0.

## 0.3.1 (2026-08-14)

### Added

- Explicit Source Authority Cutover v1 with a read-only plan hash, `keep_owner` boundary, atomic source/Skill rollback, and success receipt.
- Public Release Resolver that rejects mutable or incomplete Releases and verifies tag/commit, GitHub asset digests, checksums, manifests, and portable contents.
- Tagged repository Marketplace and byte-identical repository/plugin Bootstrap Anchors.

### Changed

- Workstation Bootstrap is 1.7.0; Plugin is 1.2.0; Scout remains 5.5.0.
- Public `main` is documented as the sole engineering authority; consumer release installation and contributor editable setup are separate paths.

## 0.3.0 (2026-08-14)

### Added

- Atomic multi-card Review Pack confirmation with exact visible-selection binding.
- Physical containment and private-permission checks for instruction and Store targets.
- Commit-bound public source manifests with an optional private Global Owner.
- Allowlisted public-export and artifact verification design.
- Public engineering-authority cutover contract with a one-time seed, explicit activation gate, and private-repository archive boundary.

### Changed

- Global Owner Scout Review Pack contract is v4 and Scout is 5.5.0.
- Workstation Bootstrap is 1.6.0; Plugin is 1.1.0.
- Cross-platform containment accepts only OS-owned top-level POSIX directory mappings while continuing to reject user-controlled aliases.
- Recursive public allowlists have runtime-independent semantics; CI separates repeated hosted-runner performance observations from the functional matrix and adds a positive synthetic release consumer, while the hard budget remains owned by the supported local acceptance environment.
- Public release tooling distinguishes an exact pre-cutover export snapshot from post-cutover public-native development and prepares a public-only verified draft; immutable publication remains a separately authorized administrator operation.
- Public-facing license and release-boundary guidance now describes the exported checkout's actual SPDX metadata instead of retaining private Phase A status text.
- Public export normalizes all selected UTF-8 source and license bytes to LF, so the initial public snapshot is independent of the private checkout's line-ending policy.
- Contract tests distinguish the private export-authority surface from the exported public checkout, so public CI validates portable consumers without requiring intentionally excluded private templates or marketplace files.
- Release archives prune ignored interpreter and log noise created by prior validation while still rejecting the same paths when they are tracked source, so the test-to-release sequence remains composable without weakening the artifact boundary.
- The positive release smoke follows the active authority context: private engineering validates export through consumption, an initial public checkout validates its own tagged snapshot through consumption, and a public-active checkout validates the tracked authority marker without requiring private export templates.
- Public exports include an LF-enforcing `.gitattributes`, keeping the receipt-bound snapshot stable when Windows consumers clone under a global `core.autocrlf=true` policy.
- The release draft job checks out the tagged repository before `gh release create --verify-tag`, so the independent job can verify the tag instead of failing outside a Git worktree.

### Security

- Approval content, target-before identity, symlink/reparse points, hardlinks, Store ancestry, and platform permissions fail closed.
- Core and Bootstrap Skill installation, privacy scans, and portable archive traversal reject nested aliases instead of following or silently omitting them; Windows Store ACL verification checks protected-DACL principals semantically.

## 0.2.0

- Historical rollback release. Core v1 is a breaking replacement and does not restore the former five-verb lifecycle.
